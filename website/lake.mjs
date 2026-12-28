import vscode from '../editors/vscode/package.json' with { type: 'json' };

export const lake = {
  name: 'lake',
  type: 'dark',
  colors: { 'editor.background': '#050f1a', 'editor.foreground': '#d8e4ea' },
  tokenColors:
    vscode.contributes.configurationDefaults['editor.tokenColorCustomizations'].textMateRules,
};
