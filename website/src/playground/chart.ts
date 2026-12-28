const SVG = 'http://www.w3.org/2000/svg';
const HEIGHT = 230;
const PAD = { top: 12, right: 12, bottom: 26, left: 48 };

const percent = (x: number, digits = 1) =>
  `${x < 0 ? '−' : ''}${Math.abs(x * 100).toFixed(digits)}%`;
const day = (iso: string, options: Intl.DateTimeFormatOptions) =>
  new Date(iso + 'T00:00:00Z').toLocaleDateString('en-GB', { ...options, timeZone: 'UTC' });

function svg(name: string, attrs: Record<string, string | number>, parent: Element) {
  const el = document.createElementNS(SVG, name);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  return parent.appendChild(el);
}

function ticks(low: number, high: number) {
  const step = [0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5].find((s) => (high - low) / s <= 5) ?? 10;
  const out = [];
  for (let i = Math.floor(low / step); i <= Math.ceil(high / step); i++) out.push(i * step);
  return out;
}

/** Growth of the strategy next to simply holding all the stocks. */
export function drawChart(box: HTMLElement, dates: string[], mine: number[], hold: number[]) {
  const series = [
    { name: 'your strategy', kind: 'mine', values: mine.map((x) => x - 1) },
    { name: 'holding all 50 stocks', kind: 'hold', values: hold.map((x) => x - 1) },
  ];
  box.tabIndex = 0;
  box.setAttribute('role', 'group');
  const ends = series.map((s) => `${s.name}: ${percent(s.values.at(-1)!)}`).join(', ');
  box.setAttribute('aria-label', `Growth over time. ${ends}. Use the arrow keys to read each day.`);

  const legend = box.appendChild(document.createElement('p'));
  legend.className = 'legend';
  for (const s of series) {
    const item = legend.appendChild(document.createElement('span'));
    item.className = s.kind;
    item.textContent = s.name;
  }
  const plot = box.appendChild(document.createElement('div'));
  plot.className = 'plot';
  const tip = box.appendChild(document.createElement('div'));
  tip.className = 'tip';
  tip.setAttribute('role', 'status');
  tip.hidden = true;

  const all = series.flatMap((s) => s.values);
  const ys = ticks(Math.min(0, ...all), Math.max(0, ...all));
  const [low, high] = [ys[0], ys.at(-1)!];
  let width = 0;
  let at = dates.length - 1;
  const x = (i: number) =>
    PAD.left + (i / Math.max(1, dates.length - 1)) * (width - PAD.left - PAD.right);
  const y = (v: number) =>
    PAD.top + (1 - (v - low) / (high - low)) * (HEIGHT - PAD.top - PAD.bottom);

  function draw() {
    width = plot.clientWidth;
    if (!width) return;
    plot.replaceChildren();
    tip.hidden = true;
    const root = svg('svg', { width, height: HEIGHT, 'aria-hidden': 'true' }, plot);
    for (const v of ys) {
      const zero = Math.abs(v) < 1e-9;
      const line = { x1: PAD.left, x2: width - PAD.right, y1: y(v), y2: y(v) };
      svg('line', { ...line, class: zero ? 'zero' : 'grid' }, root);
      const label = { x: PAD.left - 8, y: y(v) + 4, 'text-anchor': 'end' };
      svg('text', label, root).textContent = percent(zero ? 0 : v, 0);
    }
    const months = dates.flatMap((d, i) => (i && d.slice(0, 7) !== dates[i - 1].slice(0, 7) ? [i] : []));
    const every = Math.ceil(months.length / Math.max(2, Math.floor((width - PAD.left) / 85)));
    months
      .filter((i, n) => n % every === 0 && x(i) < width - 40)
      .forEach((i) => {
        const long = dates.length > 300;
        svg('text', { x: x(i), y: HEIGHT - 6, 'text-anchor': 'middle' }, root).textContent = day(
          dates[i],
          long ? { month: 'short', year: 'numeric' } : { month: 'short' },
        );
      });
    for (const s of [...series].reverse()) {
      const points = s.values.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(' ');
      svg('polyline', { points, class: s.kind }, root);
    }
    const hair = svg('line', { y1: PAD.top, y2: HEIGHT - PAD.bottom, class: 'hair' }, root);
    const dots = series.map((s) => svg('circle', { r: 4, class: s.kind }, root));
    hair.setAttribute('visibility', 'hidden');
    dots.forEach((d) => d.setAttribute('visibility', 'hidden'));

    const show = (i: number) => {
      at = Math.min(dates.length - 1, Math.max(0, i));
      hair.setAttribute('visibility', 'visible');
      hair.setAttribute('x1', String(x(at)));
      hair.setAttribute('x2', String(x(at)));
      dots.forEach((d, n) => {
        d.setAttribute('visibility', 'visible');
        d.setAttribute('cx', String(x(at)));
        d.setAttribute('cy', String(y(series[n].values[at])));
      });
      tip.replaceChildren();
      tip.append(day(dates[at], { day: 'numeric', month: 'short', year: 'numeric' }));
      for (const s of series) {
        const row = tip.appendChild(document.createElement('div'));
        row.className = s.kind;
        row.appendChild(document.createElement('strong')).textContent = percent(s.values[at]);
        row.append(` ${s.name}`);
      }
      tip.hidden = false;
      const left = x(at) + 14 + tip.offsetWidth > width ? x(at) - tip.offsetWidth - 14 : x(at) + 14;
      tip.style.left = `${Math.max(0, left)}px`;
    };
    const hide = () => {
      tip.hidden = true;
      [hair, ...dots].forEach((el) => el.setAttribute('visibility', 'hidden'));
    };
    root.addEventListener('pointermove', (e) => {
      const from = e.clientX - root.getBoundingClientRect().left - PAD.left;
      show(Math.round((from / (width - PAD.left - PAD.right)) * (dates.length - 1)));
    });
    root.addEventListener('pointerleave', hide);
    box.onfocus = () => box.matches(':focus-visible') && show(at);
    box.onblur = hide;
    box.onkeydown = (e) => {
      const step = { ArrowLeft: -1, ArrowRight: 1, PageUp: -21, PageDown: 21 }[e.key];
      if (!step) return;
      e.preventDefault();
      show(at + step);
    };
  }
  new ResizeObserver(() => plot.clientWidth !== width && draw()).observe(plot);
  draw();
}
