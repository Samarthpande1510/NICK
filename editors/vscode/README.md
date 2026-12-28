# NICK for VS Code

Colours, outline, hover help and completion for `.nick` files, plus:

- look-ahead errors while you type, with quick fixes
- timing hints: when each signal is known and when each rule trades (`nick.timingHints`)
- `nk fmt` on save (turn it off with `"[nick]": { "editor.formatOnSave": false }`)
- closing brackets and braces added for you

## Install

```
cd editors/vscode
npx @vscode/vsce package --allow-missing-repository
code --install-extension nick-lang-0.8.0.vsix
```

Or in VS Code: Extensions panel, `...` menu, *Install from VSIX...*. Errors, hints and formatting come from `nk lsp`. With an older `nk` that doesn't have it, the extension falls back to `nk check`. It uses `.venv/bin/nk` in the workspace, or set `nick.command`.

## Change it

- New or renamed built-in, field or dataset: run `python editors/vscode/generate.py` (the grammar and hover text are generated from `src/nick`). `tests/test_vscode.py` fails if you forget.
- Colours: `configurationDefaults` in `package.json`.
- Tests: `npm install && npm test`.
- Try changes live: open this folder in VS Code and press F5.
