---
title: Set up your editor
description: See errors while you type, in VS Code or any other editor.
---

With NICK in your editor, you don’t have to run `nk check` by hand. You get:

- **Errors while you type**, underlined, with a fix you can click.
- **Timing hints** in grey: when each signal is known, and when each rule trades.
- **A tidy file.** The [formatter](../commands/#nk-fmt-tidy-it-up) runs when you save.
- **Help** when you point at a word, and suggestions as you type.
- **Closing brackets.** Type `{` and the `}` appears.

## VS Code

Install the NICK extension. It isn’t in the VS Code store yet, so for now the [README explains how to build it](https://github.com/Samarthpande1510/NICK#-quick-start).

When you see a red line, put the cursor on it and press `Ctrl+.` (`Cmd+.` on a Mac) to see the fix.

Don’t like something? Open the settings and search for `nick`:

| Setting | What it does |
| --- | --- |
| `nick.timingHints` | shows or hides the grey timing hints |
| `nick.checkOnType` | checks while you type, or only when you save |
| `nick.command` | where `nk` is, if VS Code can’t find it |

To stop the tidying on save, add this to your `settings.json`:

```json
"[nick]": { "editor.formatOnSave": false }
```

## Any other editor

NICK has a language server, which most editors can use. Tell yours to run `nk lsp` for files ending in `.nick`.

**Neovim** (0.11 or newer), in `init.lua`:

```lua
vim.filetype.add({ extension = { nick = "nick" } })
vim.lsp.config("nick", { cmd = { "nk", "lsp" }, filetypes = { "nick" } })
vim.lsp.enable("nick")
vim.lsp.inlay_hint.enable()
```

**Helix**, in `languages.toml`:

```toml
[language-server.nick]
command = "nk"
args = ["lsp"]

[[language]]
name = "nick"
scope = "source.nick"
file-types = ["nick"]
comment-token = "#"
language-servers = ["nick"]
auto-format = true
```

In other editors, look for “language server” or “LSP” in the settings.
