#!/usr/bin/env python3
"""Talk to the guild. Speech in English or Portuguese becomes an English instruction.

  voice.py listen [--to TAB] [--from-window NAME] [--yes] [--seconds N]
                                record from the mic, stop on silence or Enter, show what was
                                heard and the English, then type it into a tab (asks first)
  voice.py text <audio file>    JSON: {"lang", "heard", "english", "translated_by"}
  voice.py setup                check ffmpeg, whisper-cli and the model; download the model
  voice.py status               what is installed

Everything runs on this Mac: whisper.cpp hears and detects the language. When the speech is not
English, the claude CLI rewrites it in English (keeping ticket keys, PR numbers and code words);
without claude, whisper's own --translate is used. Audio files are deleted after use. Each
message sent is logged with both versions in ~/.guild/voice/log.jsonl.
"""
import json
import os
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

GUILD_HOME = os.environ.get("GUILD_HOME", os.path.expanduser("~/.guild"))
VOICE = os.path.join(GUILD_HOME, "voice")
BIN = os.path.dirname(os.path.realpath(__file__))
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-%s.bin"
LANGS = {"en": "English", "pt": "Portuguese"}


def config():
    cfg = {"model": "small", "mic": "0", "silence_db": -35, "silence_seconds": 1.4, "max_seconds": 60,
           "translate_with": "claude"}
    try:
        cfg.update(json.load(open(os.path.join(GUILD_HOME, "local", "voice.json"))))
    except (OSError, ValueError):
        pass
    return cfg


def model_path(cfg=None):
    name = (cfg or config())["model"]
    return os.path.join(VOICE, "models", "ggml-%s.bin" % name)


def whisper_bin():
    return shutil.which("whisper-cli") or shutil.which("whisper-cpp") or ""


# ── hearing ───────────────────────────────────────────────────────────────────
def to_wav(src):
    """Any audio (a browser's webm, an m4a) to 16 kHz mono wav, which whisper reads."""
    fd, out = tempfile.mkstemp(suffix=".wav", prefix="guild-voice-")
    os.close(fd)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-ac", "1", "-ar", "16000", out],
                       capture_output=True, text=True, timeout=60)
    if r.returncode:
        os.unlink(out)
        raise RuntimeError("could not read the audio: " + (r.stderr.strip()[:200] or "ffmpeg failed"))
    return out


def whisper(wav, translate=False, lang="auto"):
    """Runs whisper.cpp. Returns (language code, text)."""
    exe, model = whisper_bin(), model_path()
    if not exe:
        raise RuntimeError("whisper-cli is not installed. Run: brew install whisper-cpp")
    if not os.path.exists(model):
        raise RuntimeError("no Whisper model. Run: guild voice setup")
    prefix = wav[:-4] + (".tr" if translate else "")
    argv = [exe, "-m", model, "-f", wav, "-l", lang, "-nt", "-np", "-oj", "-of", prefix,
            "-t", str(max(2, (os.cpu_count() or 4) - 2))]
    if translate:
        argv.append("-tr")
    r = subprocess.run(argv, capture_output=True, text=True, timeout=180)
    try:
        data = json.load(open(prefix + ".json"))
    except (OSError, ValueError):
        raise RuntimeError("whisper failed: " + (r.stderr.strip().splitlines() or ["no output"])[-1][:200])
    finally:
        try:
            os.unlink(prefix + ".json")
        except OSError:
            pass
    text = " ".join(seg.get("text", "").strip() for seg in data.get("transcription", []))
    text = re.sub(r"\[(?:BLANK_AUDIO|MUSIC|NOISE|SILENCE)\]|\((?:music|silence|noise)\)", "", text, flags=re.I)
    return (data.get("result") or {}).get("language", lang if lang != "auto" else ""), " ".join(text.split())


TRANSLATE_PROMPT = """Rewrite this spoken instruction as one clear English instruction for a coding agent.
It was spoken in %s and transcribed by speech recognition, so fix obvious recognition mistakes.
Keep names, ticket keys (like ABC-123), PR numbers, file names, commands and code words exactly.
Do not add anything, do not answer it, and do not explain. Output only the English text.

Spoken text: %s"""


def translate_claude(text, lang):
    if not shutil.which("claude"):
        return ""
    try:
        r = subprocess.run(["claude", "-p", TRANSLATE_PROMPT % (LANGS.get(lang, lang), json.dumps(text)), "--model", "haiku"],
                           capture_output=True, text=True, timeout=45)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    out = (r.stdout or "").strip().strip('"').strip()
    return out if r.returncode == 0 and 0 < len(out) < 4000 else ""


def understand(audio):
    """Audio file to {"lang", "heard", "english", "translated_by"}. The English is what gets sent."""
    wav = to_wav(audio)
    try:
        lang, heard = whisper(wav)
        result = {"lang": lang, "heard": heard, "english": heard, "translated_by": ""}
        if not heard or lang == "en":
            return result
        english = translate_claude(heard, lang) if config()["translate_with"] == "claude" else ""
        if english:
            result.update(english=english, translated_by="claude")
        else:
            _, english = whisper(wav, translate=True, lang=lang)
            result.update(english=english or heard, translated_by="whisper")
        return result
    finally:
        os.unlink(wav)


# ── recording ─────────────────────────────────────────────────────────────────
def record(out_wav, cfg, max_seconds=None, say=print):
    """Records from the Mac mic until a pause after speech, Enter, or the time limit."""
    max_seconds = max_seconds or cfg["max_seconds"]
    mic = str(cfg["mic"])
    argv = ["ffmpeg", "-hide_banner", "-nostats", "-y", "-f", "avfoundation", "-i", ":" + mic,
            "-af", "silencedetect=n=%sdB:d=%s" % (cfg["silence_db"], cfg["silence_seconds"]),
            "-ac", "1", "-ar", "16000", "-t", str(max_seconds), out_wav]
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL, text=True)
    state = {"spoke": False, "stop": "", "err": []}

    def watch():
        for line in p.stderr:
            state["err"].append(line)
            if "silence_end" in line:
                state["spoke"] = True
            elif "silence_start" in line and state["spoke"]:
                state["stop"] = "pause"
                break

    t = threading.Thread(target=watch, daemon=True)
    t.start()
    started = time.time()
    tty = sys.stdin.isatty()
    while p.poll() is None and not state["stop"]:
        if tty and select.select([sys.stdin], [], [], 0.1)[0]:
            sys.stdin.readline()
            state["stop"] = "enter"
        elif not tty:
            time.sleep(0.1)
        if not state["spoke"] and time.time() - started > 10 and not state["stop"]:
            state["stop"] = "nothing heard"   # silence from the start
    if p.poll() is None:
        try:
            p.stdin.write("q")
            p.stdin.flush()
        except (BrokenPipeError, OSError):
            pass
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
    if not os.path.exists(out_wav) or os.path.getsize(out_wav) < 2000:
        err = "".join(state["err"])
        if "Input/output error" in err or "not authorized" in err.lower() or "permission" in err.lower():
            raise RuntimeError("the terminal has no microphone access. Allow it in System Settings > Privacy & Security > Microphone.")
        raise RuntimeError("no audio recorded (mic %s). See: ffmpeg -f avfoundation -list_devices true -i ''" % mic)
    return state["stop"] or "time limit"


# ── routing and log ───────────────────────────────────────────────────────────
def pick_tab(to="", from_window=""):
    """Where the words go: --to wins, then the tab you spoke from, else the first quartermaster."""
    sys.path.insert(0, BIN)
    import console
    open_tabs = console.windows()
    for name in (to, from_window):
        if name and name in open_tabs and (name == "qm" or name.startswith("qm-") or
                                           os.path.isdir(os.path.join(console.QUESTS, name))):
            return name
    if to:
        raise RuntimeError("%s has no open tab" % to)
    return "qm" if "qm" in open_tabs else ""


def log(entry):
    os.makedirs(VOICE, exist_ok=True)
    entry = dict(entry, at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    with open(os.path.join(VOICE, "log.jsonl"), "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def send(tab, english, heard="", lang=""):
    sys.path.insert(0, BIN)
    import console
    did = console.send(tab, english)
    log({"to": tab, "lang": lang, "heard": heard, "sent": english})
    return did


# ── commands ──────────────────────────────────────────────────────────────────
def cmd_listen(args):
    to = from_window = ""
    yes, seconds = False, None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--to" and i + 1 < len(args):
            to, i = args[i + 1], i + 1
        elif a == "--from-window" and i + 1 < len(args):
            from_window, i = args[i + 1], i + 1
        elif a == "--seconds" and i + 1 < len(args):
            seconds, i = int(args[i + 1]), i + 1
        elif a in ("--yes", "-y"):
            yes = True
        else:
            sys.exit("usage: guild listen [--to TAB] [--yes] [--seconds N]")
        i += 1
    cfg = config()
    tab = pick_tab(to, from_window)
    if not tab:
        sys.exit("no quartermaster tab is open. Start the cockpit with: guild up")
    print("Listening for %s. Speak English or Portuguese. Stops when you pause, or press Enter." % tab, flush=True)
    fd, wav = tempfile.mkstemp(suffix=".wav", prefix="guild-voice-")
    os.close(fd)
    try:
        record(wav, cfg, seconds)
        print("Thinking...", flush=True)
        r = understand(wav)
    finally:
        if os.path.exists(wav):
            os.unlink(wav)
    if not r["heard"]:
        print("I heard nothing. Try again closer to the mic.")
        return 1
    if r["lang"] != "en":
        print("Heard (%s): %s" % (r["lang"] or "?", r["heard"]))
    print("English:     %s" % r["english"])
    text = r["english"]
    if not yes:
        if not sys.stdin.isatty():
            sys.exit("not sent: no terminal to confirm in (use --yes)")
        ans = input("Send to %s? [Enter = send, e = edit, n = cancel] " % tab).strip().lower()
        if ans in ("n", "no", "c", "cancel"):
            print("Cancelled.")
            return 0
        if ans in ("e", "edit"):
            text = input("Edit: ") or text
    print(send(tab, text, r["heard"], r["lang"]), "to", tab)
    return 0


def cmd_setup():
    ok = True
    if shutil.which("ffmpeg"):
        print("ffmpeg       ok")
    else:
        ok = False
        print("ffmpeg       missing: brew install ffmpeg")
    if whisper_bin():
        print("whisper-cli  ok (%s)" % whisper_bin())
    else:
        ok = False
        print("whisper-cli  missing: brew install whisper-cpp")
    path = model_path()
    if os.path.exists(path):
        print("model        ok (%s, %d MB)" % (path, os.path.getsize(path) // 2**20))
    else:
        name = config()["model"]
        print("model        downloading ggml-%s.bin from Hugging Face (small is about 466 MB)..." % name, flush=True)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        urllib.request.urlretrieve(MODEL_URL % name, path + ".part")
        os.replace(path + ".part", path)
        print("model        ok (%s)" % path)
    print("translation  %s" % ("claude CLI" if shutil.which("claude") else "whisper --translate (claude CLI not found)"))
    print("mic          %s (set \"mic\" in ~/.guild/local/voice.json; list: ffmpeg -f avfoundation -list_devices true -i '')"
          % config()["mic"])
    return 0 if ok else 1


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__.strip())
        return 0
    cmd, rest = argv[0], argv[1:]
    try:
        if cmd == "listen":
            return cmd_listen(rest)
        if cmd == "text" and rest:
            print(json.dumps(understand(rest[0]), ensure_ascii=False))
            return 0
        if cmd == "setup":
            return cmd_setup()
        if cmd == "status":
            print(json.dumps({"whisper": whisper_bin(), "model": model_path() if os.path.exists(model_path()) else "",
                              "ffmpeg": shutil.which("ffmpeg") or "", "claude": shutil.which("claude") or ""}))
            return 0
    except (RuntimeError, ValueError) as e:
        print("voice: %s" % e, file=sys.stderr)
        return 1
    print(__doc__.strip())
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
