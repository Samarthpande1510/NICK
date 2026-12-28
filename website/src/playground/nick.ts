export interface Problem {
  code: string;
  severity: 'error' | 'warning';
  message: string;
  help: string | null;
  line: number;
  col: number;
  end_line: number;
  end_col: number;
  text: string;
}

export interface Trade {
  symbol: string;
  side: string;
  bought: string;
  sold: string | null;
  return: number | null;
}

export interface Outcome {
  name: string;
  assumptions: string[];
  problem?: string;
  metrics?: Record<string, number | null>;
  final?: number;
  dates?: string[];
  equity?: number[];
  hold?: number[];
  notes?: string[];
  trades?: Trade[];
}

export interface RunResult {
  ok: boolean;
  problems: Problem[];
  strategies: Outcome[];
}

export type State = 'loading' | 'ready' | 'failed';

export class Stopped extends Error {}

/** Talks to the worker that has NICK in it. */
export class Nick {
  state: State = 'loading';
  private worker!: Worker;
  private waiting = new Map<number, { done: (x: any) => void; fail: (e: Error) => void }>();
  private next = 0;

  constructor(private changed: (state: State) => void) {
    this.start();
  }

  private start() {
    this.set('loading');
    this.worker = new Worker(new URL('./worker.ts', import.meta.url), { type: 'module' });
    this.worker.onerror = () => this.fail();
    this.worker.onmessage = ({ data }) => {
      if (data.type === 'ready') return this.set('ready');
      if (data.type === 'failed') return this.fail();
      const w = this.waiting.get(data.id);
      this.waiting.delete(data.id);
      if (data.error) w?.fail(new Error(data.error));
      else w?.done(data.out);
    };
  }

  private set(state: State) {
    this.state = state;
    this.changed(state);
  }

  private drop(e: Error) {
    this.waiting.forEach((w) => w.fail(e));
    this.waiting.clear();
  }

  private fail() {
    this.set('failed');
    this.drop(new Error('NICK could not start'));
  }

  private ask<T>(message: object): Promise<T> {
    const id = this.next++;
    return new Promise((done, fail) => {
      this.waiting.set(id, { done, fail });
      this.worker.postMessage({ id, ...message });
    });
  }

  check(src: string) {
    return this.ask<Problem[]>({ type: 'check', src });
  }

  run(src: string, period: string) {
    if (this.state === 'failed') this.start();
    return this.ask<RunResult>({ type: 'run', src, period });
  }

  stop() {
    this.worker.terminate();
    this.drop(new Stopped());
    this.start();
  }
}
