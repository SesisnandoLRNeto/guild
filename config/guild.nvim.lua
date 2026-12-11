-- guild inside your own nvim (loaded by `guild find`). Works with any config:
--   * opens a file picker (or a live grep) at start: fzf-lua, snacks, telescope, else netrw
--   * <leader>aq on selected lines (or :'<,'>GuildAsk [question]) asks the quartermaster, or the
--     quest you opened this from, about those lines. The lines, the file and the branch go in a
--     note under ~/.guild/asks; the question is typed into the tab.

local function pick(kind)
  local grep = kind == "grep"
  local ok, fzf = pcall(require, "fzf-lua")
  if ok then
    return grep and fzf.live_grep() or fzf.files()
  end
  if _G.Snacks and Snacks.picker then
    return grep and Snacks.picker.grep() or Snacks.picker.files()
  end
  local okt, tb = pcall(require, "telescope.builtin")
  if okt then
    return grep and tb.live_grep() or tb.find_files()
  end
  vim.cmd("Explore")
end
_G.GuildPick = pick

local function send(l1, l2, question)
  local file = vim.api.nvim_buf_get_name(0)
  if file == "" then
    return vim.notify("guild: open a file first", vim.log.levels.WARN)
  end
  local payload = vim.json.encode({
    file = file, start = l1, ["end"] = l2, question = question, to = vim.env.GUILD_ASK_TO or "",
    lines = vim.api.nvim_buf_get_lines(0, l1 - 1, l2, false),
    filetype = vim.bo.filetype, unsaved = vim.bo.modified,
  })
  local done = function(r)
    local msg = vim.trim((r.stdout or "") .. (r.stderr or ""))
    vim.schedule(function()
      vim.notify("guild: " .. (msg ~= "" and msg or "sent"), r.code == 0 and vim.log.levels.INFO or vim.log.levels.ERROR)
    end)
  end
  local job = vim.system({ "guild", "clarify" }, { stdin = payload, text = true }, done)
  if #vim.api.nvim_list_uis() == 0 then
    job:wait()   -- headless (tests): finish before nvim quits
  end
end

local function ask(o)
  local l1, l2 = o.line1, o.line2
  if o.args ~= "" then
    return send(l1, l2, o.args)
  end
  vim.ui.input({ prompt = ("Ask about lines %d-%d: "):format(l1, l2) }, function(q)
    if q and vim.trim(q) ~= "" then
      send(l1, l2, q)
    end
  end)
end

vim.api.nvim_create_user_command("GuildAsk", ask, { range = true, nargs = "*",
  desc = "Ask the quartermaster (or this quest) about these lines" })
vim.keymap.set("x", "<leader>aq", ":GuildAsk<CR>", { desc = "Ask the quartermaster about these lines", silent = true })
vim.keymap.set("n", "<leader>aq", "<Cmd>GuildAsk<CR>", { desc = "Ask the quartermaster about this line" })

local start = vim.g.guild_pick
if start == "files" or start == "grep" then
  vim.api.nvim_create_autocmd("VimEnter", { once = true, callback = function()
    vim.defer_fn(function() pick(start) end, 30)
  end })
end
