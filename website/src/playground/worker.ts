// Runs Python away from the page, so typing stays smooth and Stop always works.
import { loadPyodide } from 'pyodide';
import nickUrl from './nick.json?url';
import sampleUrl from './sample.npz?url';
import playground from './playground.py?raw';
import warmUp from './examples/trend.nick?raw';

const base = new URL(import.meta.env.BASE_URL.replace(/\/?$/, '/playground/'), location.origin).href;
const WHEELS = [
  'numpy-2.6.0rc1-cp314-cp314-pyemscripten_2026_0_wasm32.whl',
  'lark-1.3.1-py3-none-any.whl',
];

async function get(url: string) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`could not download ${url}`);
  return res;
}

async function start() {
  const [py, files, sample] = await Promise.all([
    loadPyodide({ indexURL: base }),
    get(nickUrl).then((r) => r.json() as Promise<Record<string, string>>),
    get(sampleUrl).then((r) => r.arrayBuffer()),
  ]);
  await py.loadPackage(
    WHEELS.map((w) => base + w),
    { messageCallback: () => {} },
  );
  py.FS.mkdirTree('/app/nick');
  for (const [name, text] of Object.entries(files)) py.FS.writeFile(`/app/nick/${name}`, text);
  py.FS.writeFile('/app/playground.py', playground);
  py.FS.writeFile('/app/sample.npz', new Uint8Array(sample));
  py.runPython(`
import sys, warnings
warnings.filterwarnings("ignore", category=RuntimeWarning)
sys.path.insert(0, "/app")
import playground
panel = playground.load_panel("/app/sample.npz")
`);
  const page = py.globals.get('playground');
  const panel = py.globals.get('panel');
  page.check(warmUp);
  return {
    check: (src: string) => page.check(src) as string,
    run: (src: string, period: string) => page.run(src, panel, period) as string,
  };
}

const ready = start();
ready.then(
  () => postMessage({ type: 'ready' }),
  (e) => postMessage({ type: 'failed', error: String(e) }),
);

onmessage = async ({ data }) => {
  const nick = await ready.catch(() => null);
  if (!nick) return;
  try {
    const out = data.type === 'run' ? nick.run(data.src, data.period) : nick.check(data.src);
    postMessage({ id: data.id, out: JSON.parse(out) });
  } catch (e) {
    const last = String((e as Error).message).trim().split('\n').at(-1);
    postMessage({ id: data.id, error: last });
  }
};
