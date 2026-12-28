// Puts everything the playground needs next to the page: Python, two packages and NICK itself.
import { createHash } from 'node:crypto';
import { copyFile, mkdir, readFile, readdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';

const here = import.meta.dirname;
const out = join(here, 'public/playground');
const nick = join(here, '../src/nick');

const PYODIDE = ['pyodide.asm.mjs', 'pyodide.asm.wasm', 'python_stdlib.zip', 'pyodide-lock.json'];
const WHEELS = [
  {
    // the first numpy on PyPI built for browsers
    url: 'https://files.pythonhosted.org/packages/17/b2/61f2d05541958d904dd53fc991ad5f40211958b96a78fd79ecc5f3b18d3f/numpy-2.6.0rc1-cp314-cp314-pyemscripten_2026_0_wasm32.whl',
    sha256: 'e716de8a724cf127b8a0accf200d13cc1f985021dfa99894085ea60c16755da8',
  },
  {
    url: 'https://files.pythonhosted.org/packages/82/3d/14ce75ef66813643812f3093ab17e46d3a206942ce7376d31ec2d36229e7/lark-1.3.1-py3-none-any.whl',
    sha256: 'c629b661023a014c37da873b4ff58a817398d12635d3bbb2c5a03be7fe5d1e12',
  },
];

const sha256 = (data) => createHash('sha256').update(data).digest('hex');

async function wheel({ url, sha256: expected }) {
  const path = join(out, url.split('/').at(-1));
  const have = await readFile(path).catch(() => null);
  if (have && sha256(have) === expected) return;
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url}: ${res.status}`);
  const data = Buffer.from(await res.arrayBuffer());
  if (sha256(data) !== expected) throw new Error(`${url} is not the file we expected`);
  await writeFile(path, data);
}

await mkdir(out, { recursive: true });
for (const f of PYODIDE) await copyFile(join(here, 'node_modules/pyodide', f), join(out, f));
await Promise.all(WHEELS.map(wheel));

const files = {};
for (const f of (await readdir(nick)).sort()) {
  if (/\.(py|lark)$/.test(f)) files[f] = await readFile(join(nick, f), 'utf8');
}
await writeFile(join(here, 'src/playground/nick.json'), JSON.stringify(files));
