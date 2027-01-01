// Counts visits to these docs. No cookies and no names. Open the site with ?me to leave your own browser out.
const SEND_TO = 'https://samarthpande-portfolio.vercel.app/api/docs-hit';
const KEY = 'nick-visit';
const BREAK = 30 * 60_000;

type Step = [at: number, what: string, seconds: number];
interface Visit {
  id: string;
  start: number;
  seen: number;
  from: string;
  ref: string;
  screen: string;
  cores: number;
  memory: number;
  model: string;
  active: number;
  pages: Record<string, number>;
  read: Record<string, number>;
  did: Record<string, number>;
  links: Record<string, number>;
  path: Step[];
}

const clean = (s: string | null) =>
  (s ?? '')
    .toLowerCase()
    .replace(/[^a-z0-9._-]+/g, '-')
    .slice(0, 40);
const query = new URLSearchParams(location.search);
const base = import.meta.env.BASE_URL.replace(/\/?$/, '/');
const page = location.pathname.slice(base.length).replace(/\/$/, '') || 'home';

function isOwn() {
  try {
    if (query.has('me')) localStorage.setItem('own-visits', 'skip');
    return localStorage.getItem('own-visits') === 'skip';
  } catch {
    return false;
  }
}

const on = location.hostname === 'samarthpande1510.github.io' && !navigator.webdriver && !isOwn();

function newVisit(): Visit {
  const now = Date.now();
  return {
    id: crypto.randomUUID(),
    start: now,
    seen: now,
    from: clean(query.get('from') ?? query.get('utm_source')),
    ref: document.referrer,
    screen: `${screen.width}x${screen.height}`,
    cores: navigator.hardwareConcurrency || 0,
    memory: (navigator as { deviceMemory?: number }).deviceMemory ?? 0,
    model: '',
    active: 0,
    pages: {},
    read: {},
    did: {},
    links: {},
    path: [],
  };
}

// The visit lives in the tab, so moving between pages stays one visit
function load(): Visit {
  try {
    const old: Visit | null = JSON.parse(sessionStorage.getItem(KEY) ?? 'null');
    if (old && Date.now() - old.seen < BREAK) return old;
  } catch {
    // no storage, so every page is its own visit
  }
  return newVisit();
}

function save() {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(visit));
  } catch {
    // see load
  }
}

let visit: Visit;
let sent = '';
let touched = Date.now();
let last = Date.now();
let wait = 10;
let next = 0;

const round = (n: number) => Math.round(n * 10) / 10;
const add = (to: Record<string, number>, key: string, n = 1) => {
  to[key] = round((to[key] ?? 0) + n);
};
const step = (what: string) => {
  if (visit.path.length < 80)
    visit.path.push([Math.round((Date.now() - visit.start) / 1000), what, 0]);
};

function send() {
  const { start, seen, ...rest } = visit;
  const now = JSON.stringify(rest);
  if (now === sent) return;
  sent = now;
  const elapsed = Math.round((Date.now() - start) / 1000);
  // Plain text, so the browser needs no permission check from the other site first
  const body = JSON.stringify({ ...rest, elapsed });
  try {
    if (!navigator.sendBeacon(SEND_TO, body))
      fetch(SEND_TO, { method: 'POST', mode: 'no-cors', body, keepalive: true }).catch(() => {});
  } catch {
    // counting must never break the docs
  }
}

function scrolled() {
  const { scrollHeight } = document.documentElement;
  const down = Math.round(Math.min(1, (scrollY + innerHeight) / scrollHeight) * 100);
  visit.read[page] = Math.max(visit.read[page] ?? 0, down);
}

function arrive() {
  visit = load();
  last = touched = Date.now();
  wait = 10;
  next = last + wait * 1000;
  const before = visit.path.findLast(([, what]) => what.startsWith('page:'));
  if (before?.[1] !== `page:${page}`) step(`page:${page}`);
  visit.pages[page] ??= 0;
  save();
  send();
}

function tick() {
  const now = Date.now();
  const gone = Math.min(2, (now - last) / 1000);
  last = now;
  if (document.hidden || now - touched > 90_000) return;
  visit.active = round(visit.active + gone);
  visit.seen = now;
  add(visit.pages, page, gone);
  const here = visit.path.findLast(([, what]) => what === `page:${page}`);
  if (here) here[2] = round(here[2] + gone);
  scrolled();
  save();
  if (now > next) {
    send();
    wait = Math.min(60, wait * 1.5);
    next = now + wait * 1000;
  }
}

/** Notes something the reader did, like running the playground. */
export function did(what: 'copy' | 'search' | 'run' | 'caught') {
  if (!on) return;
  add(visit.did, what);
  step(`did:${what}`);
  save();
}

function clicked(e: MouseEvent) {
  const target = e.target as Element;
  if (target.closest('.expressive-code .copy button')) return did('copy');
  const a = target.closest<HTMLAnchorElement>('a[href]');
  if (!a || a.origin === location.origin) return;
  const to = (a.hostname.replace(/^www\./, '') + a.pathname).replace(/\/$/, '').slice(0, 70);
  add(visit.links, to);
  step(`link:${to}`);
  save();
  send();
}

function searching(e: FocusEvent) {
  if ((e.target as Element).closest('site-search dialog input')) did('search');
}

if (on) {
  arrive();
  (navigator as { userAgentData?: { getHighEntropyValues(k: string[]): Promise<{ model?: string }> } })
    .userAgentData?.getHighEntropyValues(['model'])
    .then((d) => (visit.model = d.model ?? ''))
    .catch(() => {});
  setInterval(tick, 1000);
  for (const e of ['pointerdown', 'pointermove', 'keydown', 'wheel', 'touchstart'])
    addEventListener(e, () => (touched = Date.now()), { passive: true, capture: true });
  document.addEventListener('click', clicked, true);
  document.addEventListener('auxclick', clicked, true);
  document.addEventListener('focusin', searching);
  document.addEventListener('visibilitychange', () => {
    last = Date.now();
    if (document.hidden) send();
  });
  addEventListener('pagehide', () => {
    save();
    send();
  });
  // The back button can bring this page back with an old copy of the visit
  addEventListener('pageshow', (e) => e.persisted && arrive());
}
