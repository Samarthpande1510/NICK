import { drawChart } from './chart';
import type { Outcome, Problem, RunResult } from './nick';

type Child = Node | string | null | undefined | false;

function h(tag: string, className = '', ...children: Child[]) {
  const el = document.createElement(tag);
  if (className) el.className = className;
  el.append(...children.filter((c): c is Node | string => !!c));
  return el;
}

const percent = (x: number | null | undefined) =>
  x == null ? 'not known' : `${x < 0 ? '−' : ''}${Math.abs(x * 100).toFixed(1)}%`;
const rupees = (x: number) => '₹' + Math.round(x).toLocaleString('en-IN');

function link(text: string, href: string) {
  const a = document.createElement('a');
  a.href = href;
  a.textContent = text;
  return a;
}

// `code` in a message
function words(text: string) {
  return text.split('`').map((part, i) => (i % 2 ? h('code', '', part) : part));
}

// long notes wrap, but the line of code and the ^^^ under it must stay lined up
function printed(text: string) {
  const lines = text.split('\n');
  return h('pre', '', ...lines.map((l) => h('div', /^\s*\d* (\||-->)/.test(l) ? '' : 'wrap', l || ' ')));
}

function problemCard(p: Problem, docs: string, goTo: (p: Problem) => void) {
  const page = /^E0/.test(p.code) ? `errors/${p.code.toLowerCase()}/` : 'errors/typing/';
  const where = p.line > 0 && h('button', 'where', `Go to line ${p.line}`);
  if (where) where.addEventListener('click', () => goTo(p));
  return h(
    'article',
    `problem ${p.severity}`,
    printed(p.text),
    h(
      'p',
      'links',
      where,
      p.severity === 'error' && link(`What ${p.code} means`, docs + page),
    ),
  );
}

function table(head: string[], rows: string[][]) {
  const cells = (tag: string, row: string[]) => h('tr', '', ...row.map((c) => h(tag, '', c)));
  return h(
    'div',
    'scroll',
    h('table', '', h('thead', '', cells('th', head)), h('tbody', '', ...rows.map((r) => cells('td', r)))),
  );
}

function more(title: string, content: Node) {
  return h('details', '', h('summary', '', title), content);
}

function monthly(o: Outcome) {
  const last = o.dates!.flatMap((d, i) =>
    d.slice(0, 7) !== o.dates![i + 1]?.slice(0, 7) ? [i] : [],
  );
  return table(
    ['Up to', 'Your strategy', 'Holding all 50'],
    last.map((i) => [o.dates![i], percent(o.equity![i] - 1), percent(o.hold![i] - 1)]),
  );
}

function outcome(o: Outcome, box: HTMLElement) {
  const card = box.appendChild(h('article', 'outcome', h('h2', '', o.name)));
  if (o.problem) {
    card.append(h('p', 'stopped', ...words(o.problem)));
    return;
  }
  const m = o.metrics!;
  const mine = m.total_return;
  const hold = o.hold!.at(-1)! - 1;
  card.append(h('p', 'fair', 'No look-ahead. This strategy never peeks at the future.'));
  for (const a of o.assumptions) card.append(h('p', 'note', `It assumes: ${a}`));
  if (mine != null) {
    const gap = Math.abs(mine - hold) < 0.0005 ? 'the same as' : mine > hold ? 'more than' : 'less than';
    card.append(
      h(
        'p',
        'headline',
        '₹10 lakh became ',
        h('strong', '', rupees(o.final!)),
        `. That’s ${percent(mine)}, ${gap} the ${percent(hold)} from holding all 50 stocks.`,
      ),
    );
  }
  const chart = card.appendChild(h('div', 'chart'));
  drawChart(chart, o.dates!, o.equity!, o.hold!);
  const stats: [string, string][] = [
    ['Per year', percent(m.cagr)],
    ['Worst fall', percent(m.max_drawdown)],
    ['Bumpiness (volatility)', percent(m.volatility)],
    ['Sharpe', m.sharpe == null ? 'not known' : m.sharpe.toFixed(2).replace('-', '−')],
    ['Trades', String(m.trades ?? 0)],
    ['Trades won', percent(m.win_rate)],
    ['Costs paid', rupees(m.costs_paid ?? 0)],
  ];
  card.append(h('dl', 'stats', ...stats.map(([k, v]) => h('div', '', h('dt', '', k), h('dd', '', v)))));
  for (const n of o.notes!) card.append(h('p', 'note', n));
  if (o.trades!.length) {
    const rows = o.trades!.map((t) => [
      t.symbol,
      t.side,
      t.bought,
      t.sold ?? 'still open',
      t.return == null ? '' : percent(t.return),
    ]);
    card.append(more('Every trade', table(['Stock', 'Side', 'Opened', 'Closed', 'Result'], rows)));
  }
  card.append(more('Month by month', monthly(o)));
}

export function showResults(
  box: HTMLElement,
  r: RunResult,
  docs: string,
  goTo: (p: Problem) => void,
) {
  box.replaceChildren();
  const errors = r.problems.filter((p) => p.severity === 'error').length;
  if (!r.ok) {
    const title = errors === 1 ? 'NICK stopped this strategy' : `NICK found ${errors} problems`;
    box.append(h('h2', '', title), h('p', '', 'Nothing was tested. Fix this and press Run again.'));
  }
  r.problems.forEach((p) => box.append(problemCard(p, docs, goTo)));
  r.strategies.forEach((o) => outcome(o, box));
  if (r.ok) {
    box.append(
      h('p', 'note', 'These companies and prices are made up, so this says nothing about real markets.'),
    );
  }
}

export function showMessage(box: HTMLElement, title: string, text: string) {
  box.replaceChildren(h('h2', '', title), h('p', '', text));
}
