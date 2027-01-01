import { EditorSelection } from '@codemirror/state';
import { EditorView } from '@codemirror/view';
import trend from './examples/trend.nick?raw';
import breakout from './examples/breakout.nick?raw';
import dip from './examples/dip.nick?raw';
import cheat from './examples/cheat.nick?raw';
import { createEditor } from './editor';
import { Nick, Stopped, type Problem, type State } from './nick';
import { showMessage, showResults } from './results';
import { did } from '../visits';

const EXAMPLES: Record<string, string> = { trend, breakout, dip, cheat };
const KEY = 'nick-playground';

const root = document.querySelector<HTMLElement>('.playground')!;
const find = <T extends HTMLElement>(q: string) => root.querySelector<T>(q)!;
const button = find<HTMLButtonElement>('.run');
const status = find('.status');
const results = find('.results');
const example = find<HTMLSelectElement>('[name=example]');
const period = find<HTMLSelectElement>('[name=period]');

const saved = {
  read: () => {
    try {
      return localStorage.getItem(KEY);
    } catch {
      return null;
    }
  },
  write: (text: string) => {
    try {
      localStorage.setItem(KEY, text);
    } catch {
      // private windows can refuse, and the page works without it
    }
  },
};

let running = false;

function show(state: State = nick.state) {
  button.textContent = running ? 'Stop' : 'Run';
  status.textContent =
    state === 'failed'
      ? 'NICK could not start. Check your internet, then press Run.'
      : state === 'loading'
        ? running
          ? 'Starting NICK. Your strategy runs right after.'
          : 'Starting NICK. The first time takes a little longer.'
        : running
          ? 'Running…'
          : 'Ready';
}

const nick: Nick = new Nick((state) => queueMicrotask(() => show(state)));

function goTo(p: Problem) {
  const line = editor.state.doc.line(Math.min(p.line, editor.state.doc.lines));
  const at = Math.min(line.from + p.col - 1, line.to);
  editor.dispatch({
    selection: EditorSelection.cursor(at),
    effects: EditorView.scrollIntoView(at, { y: 'center' }),
  });
  editor.focus();
}

async function run() {
  if (running) return nick.stop();
  running = true;
  results.classList.add('old');
  const answer = nick.run(editor.state.doc.toString(), period.value);
  show();
  try {
    const found = await answer;
    showResults(results, found, root.dataset.docs!, goTo);
    did(found.ok ? 'run' : 'caught');
  } catch (e) {
    if (e instanceof Stopped) showMessage(results, 'Stopped', 'Press Run to try again.');
    else if (nick.state === 'failed')
      showMessage(results, 'NICK could not start', 'Check your internet and press Run again.');
    else showMessage(results, 'Something broke inside NICK', (e as Error).message);
  }
  running = false;
  results.classList.remove('old');
  show();
}

const editor = createEditor(
  find('.editor'),
  saved.read() ?? trend,
  (src) => nick.check(src).catch(() => []),
  run,
  saved.write,
);

button.addEventListener('click', run);
example.addEventListener('change', () => {
  const text = EXAMPLES[example.value];
  example.value = '';
  if (!text) return;
  editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: text } });
});
