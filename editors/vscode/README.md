# NICK for VS Code

Colours, outline, hover help, completion and look-ahead errors for `.nick` files.

## Install

```
cd editors/vscode
npx @vscode/vsce package --allow-missing-repository
code --install-extension nick-lang-0.1.0.vsix
```

Or in VS Code: Extensions panel, `...` menu, *Install from VSIX...*. Errors come from `nk check`; the extension uses `.venv/bin/nk` in the workspace, or set `nick.command`.

## Change it

- New or renamed built-in, field or dataset: run `python editors/vscode/generate.py` (the grammar and hover text are generated from `src/nick`). `tests/test_vscode.py` fails if you forget.
- Colours: `configurationDefaults` in `package.json`.
- Tests: `npm install && npm test`.
- Try changes live: open this folder in VS Code and press F5.
