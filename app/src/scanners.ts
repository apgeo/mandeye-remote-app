// The scanners this phone knows. All of them have the same address, so the name of the WiFi tells them apart.
import type { Connection } from './connect.ts';

export const sameScanner = (a: Connection, b: Connection) => a.url === b.url && (a.ssid && b.ssid ? a.ssid === b.ssid : a.ssid === b.ssid && a.token === b.token);

/** Damaged or old entries are left out. now: the scanner in use, from before there was a list */
export function readScanners(text: string | null, now: Connection | null): Connection[] {
  let given: unknown = null;
  try {
    given = JSON.parse(text ?? '[]');
  } catch {
    // begins anew
  }
  const list = (Array.isArray(given) ? given : []).filter((c): c is Connection => typeof c?.url === 'string' && typeof c.token === 'string' && typeof c.name === 'string')
    .map((c) => ({ url: c.url, token: c.token, ssid: c.ssid ?? null, password: c.password ?? null, name: c.name }));
  return now && !list.some((c) => sameScanner(c, now)) ? [...list, now] : list;
}

/** Puts a scanner in. One that is known keeps the name it was given here, but may have a new access code. */
export function withScanner(list: Connection[], c: Connection): { list: Connection[]; connection: Connection } {
  const old = list.find((x) => sameScanner(x, c));
  let { name } = old ?? c;
  if (!old && list.some((x) => x.name === name)) name = `${c.name} ${c.ssid ?? c.url.replace(/^https?:\/\//, '')}`; // two that are both called "mandeye"
  const connection = { ...c, name };
  return { connection, list: old ? list.map((x) => (x === old ? connection : x)) : [...list, connection] };
}

export const renamed = (list: Connection[], c: Connection, name: string) => list.map((x) => (sameScanner(x, c) ? { ...x, name: name.trim() || x.name } : x));
