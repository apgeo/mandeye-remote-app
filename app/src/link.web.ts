// The link in a browser. It behaves like LinkService.kt, but lives only as long as the page.
import { calls, Refused } from './calls.ts';
import type { Connection } from './connect.ts';
import { DemoScanner } from './demo.ts';
import { EventReader } from './events.ts';
import type { ScannerLink, Snapshot } from './link.ts';
import { fileOf } from './mediaFiles.web.ts';
import type { LinkState } from './view.ts';

const SILENCE_MS = 8000; // the gateway sends at least every 2 seconds
const ANSWER_MS = 20000;
const FILE_MS = 120_000;

let current: { connection: Connection; stop: () => void } | null = null;

/** Where the live view finds the scanner. */
export const target = () => current?.connection ?? null;

export function connect(connection: Connection, _linkLostAfterS: number): ScannerLink {
  current?.stop();
  const headers = { 'X-Mandeye-Token': connection.token };
  const listeners = new Set<(s: Snapshot) => void>();
  let now: Snapshot = { link: 'connecting', status: null };
  let running = false;
  let heard = 0;
  let stream: AbortController | null = null;
  let goOn = () => {}; // ends a pause early

  const tell = (link: LinkState, status = now.status) => {
    now = { link, status };
    listeners.forEach((l) => l(now));
  };

  // EventSource cannot send the access code in a header, therefore fetch.
  async function follow(connected: () => void) {
    const mine = stream = new AbortController();
    const silent = () => mine.abort();
    let timer = setTimeout(silent, SILENCE_MS);
    try {
      const answer = await fetch(connection.url + '/v1/events', { headers, signal: mine.signal, cache: 'no-store' });
      if (answer.status === 401) return tell('unauthorized');
      if (!answer.ok || !answer.body) return;
      const input = answer.body.getReader();
      const text = new TextDecoder();
      const events = new EventReader();
      while (true) {
        const { value, done } = await input.read();
        if (done || mine.signal.aborted) return;
        clearTimeout(timer);
        timer = setTimeout(silent, SILENCE_MS);
        heard = Date.now();
        for (const e of events.push(text.decode(value, { stream: true }))) {
          if (e.kind !== 'status') continue;
          connected();
          tell('online', JSON.parse(e.data));
        }
      }
    } finally {
      clearTimeout(timer);
      mine.abort(); // also when the scanner answered with an error: nothing may stay open
    }
  }

  async function run() {
    let pause = 1000;
    while (running) {
      try {
        await follow(() => { pause = 1000; });
      } catch {
        // no connection, silence, or something that is not a status: try again
      }
      if (!running) return;
      if (now.link === 'online') tell('lost');
      const early = await new Promise<boolean>((done) => {
        const timer = setTimeout(() => done(false), pause);
        goOn = () => { clearTimeout(timer); done(true); };
      });
      pause = early ? 1000 : Math.min(pause * 2, now.link === 'unauthorized' ? 30000 : 5000);
    }
  }

  // Browsers hold a page in the background back, so what it shows may be old when it is seen again.
  const seen = () => {
    if (globalThis.document?.visibilityState === 'hidden') return;
    if (now.link === 'online' && Date.now() - heard > SILENCE_MS) {
      tell('lost');
      stream?.abort();
    }
    goOn();
  };

  function start() {
    running = true;
    globalThis.document?.addEventListener('visibilitychange', seen);
    globalThis.addEventListener?.('online', seen);
    run();
  }

  function stop() {
    running = false;
    globalThis.document?.removeEventListener('visibilitychange', seen);
    globalThis.removeEventListener?.('online', seen);
    stream?.abort();
    goOn();
    if (current === me) current = null;
  }

  const me = { connection, stop };
  current = me;

  return {
    watch(listener) {
      listeners.add(listener);
      if (!running) start();
      listener(now);
      return () => {
        listeners.delete(listener);
        if (!listeners.size) stop();
      };
    },
    ...calls(async (method, path, body) => {
      const answer = await fetch(connection.url + path, {
        method, body, cache: 'no-store', signal: AbortSignal.timeout(ANSWER_MS), headers: body === null ? headers : { ...headers, 'Content-Type': 'application/json' },
      }).catch(() => { throw new Error('No connection to the scanner'); });
      return { code: answer.status, body: await answer.text() };
    }, async (path, name) => {
      const body = await fileOf(name);
      if (!body) throw new Refused(400, 'The file is not in this browser any more.');
      const answer = await fetch(connection.url + path, { method: 'PUT', body, cache: 'no-store', signal: AbortSignal.timeout(FILE_MS), headers: { ...headers, 'Content-Type': 'application/octet-stream' } })
        .catch(() => { throw new Error('No connection to the scanner'); });
      return { code: answer.status, body: await answer.text() };
    }),
    stop,
  };
}

export const demo = (): ScannerLink => new DemoScanner();
