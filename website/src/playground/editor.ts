import { closeBrackets, closeBracketsKeymap } from '@codemirror/autocomplete';
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands';
import { bracketMatching, indentService, indentUnit } from '@codemirror/language';
import { linter, lintGutter, type Diagnostic } from '@codemirror/lint';
import { EditorState, RangeSetBuilder, StateField, type Text } from '@codemirror/state';
import { Decoration, EditorView, keymap, lineNumbers, type DecorationSet } from '@codemirror/view';
import { createHighlighterCoreSync } from 'shiki/core';
import { createJavaScriptRegexEngine } from 'shiki/engine/javascript';
import grammar from '../../../editors/vscode/syntaxes/nick.tmLanguage.json';
import { lake } from '../../lake.mjs';
import type { Problem } from './nick';

const shiki = createHighlighterCoreSync({
  themes: [lake as any],
  langs: [{ ...grammar, name: 'nick' } as any],
  engine: createJavaScriptRegexEngine(),
});

const marks = new Map<string, Decoration>();

function colours(doc: Text): DecorationSet {
  const all = new RangeSetBuilder<Decoration>();
  const lines = shiki.codeToTokensBase(doc.toString(), { lang: 'nick', theme: 'lake' });
  lines.flat().forEach((t) => {
    if (!t.content.trim()) return;
    const f = t.fontStyle ?? 0;
    const style = [
      `color:${t.color}`,
      f & 1 && 'font-style:italic',
      f & 2 && 'font-weight:700',
      f & 4 && 'text-decoration:underline',
    ]
      .filter(Boolean)
      .join(';');
    if (!marks.has(style)) marks.set(style, Decoration.mark({ attributes: { style } }));
    all.add(t.offset, t.offset + t.content.length, marks.get(style)!);
  });
  return all.finish();
}

const highlighting = StateField.define<DecorationSet>({
  create: (s) => colours(s.doc),
  update: (now, tr) => (tr.docChanged ? colours(tr.newDoc) : now),
  provide: (f) => EditorView.decorations.from(f),
});

const indenting = indentService.of((cx, pos) => {
  const doc = cx.state.doc;
  let line = doc.lineAt(pos);
  // on Enter, the text before the cursor is the line above
  const enter = cx.simulatedBreak === pos;
  const rest = enter ? cx.lineAt(pos, 1).text : line.text;
  let above = enter ? line.text.slice(0, pos - line.from) : '';
  while (!above.trim() && line.number > 1) {
    line = doc.line(line.number - 1);
    above = line.text;
  }
  const opens = /\{\s*((#|\/\/).*)?$/.test(above) ? cx.unit : 0;
  const closes = /^\s*\}/.test(rest) ? cx.unit : 0;
  return Math.max(0, cx.countColumn(above, above.search(/\S|$/)) + opens - closes);
});

function place(doc: Text, line: number, col: number) {
  if (line < 1) return 0;
  const l = doc.line(Math.min(line, doc.lines));
  return Math.min(l.from + Math.max(0, col - 1), l.to);
}

export function toDiagnostics(doc: Text, problems: Problem[]): Diagnostic[] {
  return problems.map((p) => {
    const from = place(doc, p.line, p.col);
    const to = Math.max(from, place(doc, p.end_line, p.end_col));
    return {
      from,
      to,
      severity: p.severity,
      source: p.code,
      message: p.message + (p.help ? `\n\nTo fix it: ${p.help}` : ''),
    };
  });
}

export function createEditor(
  parent: HTMLElement,
  doc: string,
  check: (src: string) => Promise<Problem[]>,
  run: () => void,
  changed: (src: string) => void,
) {
  return new EditorView({
    parent,
    state: EditorState.create({
      doc,
      extensions: [
        lineNumbers(),
        history(),
        highlighting,
        closeBrackets(),
        bracketMatching(),
        indentUnit.of('    '),
        indenting,
        lintGutter(),
        linter(async (v) => toDiagnostics(v.state.doc, await check(v.state.doc.toString())), {
          delay: 500,
        }),
        keymap.of([
          { key: 'Mod-Enter', run: () => (run(), true) },
          ...closeBracketsKeymap,
          ...defaultKeymap,
          ...historyKeymap,
          indentWithTab,
        ]),
        EditorView.lineWrapping,
        EditorView.contentAttributes.of({ 'aria-label': 'Your strategy', spellcheck: 'false' }),
        EditorView.updateListener.of((u) => u.docChanged && changed(u.state.doc.toString())),
        EditorView.theme({}, { dark: true }),
      ],
    }),
  });
}
