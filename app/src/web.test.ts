import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { createServer, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { test } from 'node:test';
import { parseWebLink, typed, webLink } from './connect.ts';
import { DemoScanner } from './demo.ts';
import { EventReader } from './events.ts';
import type { Snapshot } from './link.ts';
import { connect, target } from './link.web.ts';
import { mainView } from './view.ts';

test('files with a version for the browser are imported without extension', () => {
  // With the extension the bundler always takes the Android version, and the page fails only when it runs.
  const root = new URL('../', import.meta.url);
  const files = ['App.tsx', ...(readdirSync(new URL('src', root), { recursive: true }) as string[]).map((f) => `src/${f}`)].filter((f) => /\.tsx?$/.test(f));
  const names = files.filter((f) => /\.web\.tsx?$/.test(f)).map((f) => f.replace(/^.*\/|\.web\.tsx?$/g, ''));
  assert.ok(names.includes('link') && names.includes('opened') && names.includes('Connect'));
  for (const f of files.filter((x) => !x.endsWith('.test.ts'))) {
    for (const [, what, from] of readFileSync(new URL(f, root), 'utf8').matchAll(/^import (.*?) from '(\..*?)';/gm)) {
      const name = /([^/]+)\.tsx?$/.exec(from)?.[1];
      assert.ok(what.startsWith('type ') || !name || !names.includes(name), `${f}: ${from}`);
    }
  }
});

test('link and address for the browser', () => {
  const c = parseWebLink('http://10.55.0.1:8080/#token=a%26b&name=Scanner%201');
  assert.deepEqual(c, { url: 'http://10.55.0.1:8080', token: 'a&b', ssid: null, password: null, name: 'Scanner 1' });
  assert.equal(parseWebLink(webLink('http://a:1', 'x&y=ö'))?.token, 'x&y=ö');
  for (const bad of ['', 'http://a/', 'http://a/#', 'http://a/#name=x', 'http://a/?token=x', 'http://a/b#token=x', 'javascript:1#token=x', 'http://a#token=%E0']) assert.equal(parseWebLink(bad), null, bad);
  assert.equal(parseWebLink('http://a/#token=x&url=http://b')?.url, 'http://a');
  assert.equal(typed(' 10.55.0.1:8080 ', ' x ')?.url, 'http://10.55.0.1:8080');
  assert.equal(typed('http://scanner/', 'x')?.url, 'http://scanner');
  for (const [a, t] of [['', 'x'], ['a', ' '], ['a b', 'x'], ['javascript:alert(1)', 'x'], ['a/b', 'x']]) assert.equal(typed(a, t), null, a);
  assert.match(mainView('unauthorized', null, true).hint!, /link/);
  assert.match(mainView('unauthorized', null).hint!, /QR code/);
});

test('events are read however the network cuts them', () => {
  const text = 'event: status\ndata: {"a":1}\n\n: comment\n\nevent:alert\r\ndata:x\r\ndata: y\r\n\r\ndata: cut';
  const expected = [{ kind: 'status', data: '{"a":1}' }, { kind: 'alert', data: 'x\ny' }];
  for (let size = 1; size <= text.length; size++) {
    const reader = new EventReader();
    const got = [];
    for (let i = 0; i < text.length; i += size) got.push(...reader.push(text.slice(i, i + size)));
    assert.deepEqual(got, expected, `pieces of ${size}`);
  }
});

test('link in the browser: online, lost, back, refused, closed', async () => {
  const status = { ...new DemoScanner().status(), state: 'recording' };
  const streams = new Set<ServerResponse>();
  const asked: string[] = [];
  let code = 'secret';
  const server = createServer(async (q, r) => {
    let body = '';
    for await (const part of q) body += part;
    asked.push(`${q.method} ${q.url} ${body}`);
    if (q.headers['x-mandeye-token'] !== code) return r.writeHead(401).end('{"error":"unauthorized","message":"Token missing or wrong."}');
    if (q.url !== '/v1/events') return q.method === 'GET' ? r.end('{"surveys":[]}') : r.writeHead(404).end('{"error":"not_found","message":"There is no such survey."}');
    streams.add(r);
    r.on('close', () => streams.delete(r));
    const event = Buffer.from(`event: status\ndata: ${JSON.stringify({ ...status, name: 'Höhle' })}\n\n`);
    r.write(event.subarray(0, event.length - 10)); // in two pieces
    setTimeout(() => r.write(event.subarray(event.length - 10)), 20);
  });
  await new Promise<void>((done) => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  const connection = { url, token: 'secret', ssid: null, password: null, name: 'x' };

  let now: Snapshot | null = null;
  const seen: string[] = [];
  const until = async (what: string, condition: () => boolean, limit = 5000) => {
    for (const end = Date.now() + limit; !condition(); await new Promise((d) => setTimeout(d, 10))) assert.ok(Date.now() < end, `${what}: ${JSON.stringify(now)}`);
  };
  const link = connect(connection, 60);
  const end = link.watch((s) => { now = s; if (seen.at(-1) !== s.link) seen.push(s.link); });
  assert.equal(target()?.url, url);
  await until('online', () => now?.link === 'online');
  assert.equal((now!.status as unknown as { name: string }).name, 'Höhle');
  assert.deepEqual(await link.surveys(), { surveys: [] });
  await assert.rejects(link.describe('a/b', { name: 'x' }), /There is no such survey/);
  assert.ok(asked.includes('PUT /v1/surveys/a%2Fb {"name":"x"}'));

  streams.forEach((s) => s.destroy());
  await until('lost', () => now?.link === 'lost');
  assert.equal(now!.status!.state, 'recording'); // the last one stays, so that "the recording continues" can be said
  assert.match(mainView(now!.link, now!.status).hint!, /recording continues/);
  await until('back', () => now?.link === 'online');

  code = 'new';
  streams.forEach((s) => s.destroy());
  await until('refused', () => now?.link === 'unauthorized');
  await assert.rejects(link.surveys(), /Token missing/);

  const again = connect({ ...connection, token: 'new' }, 60); // ends the first one
  const endAgain = again.watch((s) => { now = s; });
  await until('new code', () => now?.link === 'online');
  assert.equal(streams.size, 1);
  end();
  endAgain();
  await until('closed', () => streams.size === 0);
  assert.equal(target(), null);
  const count = asked.length;
  await new Promise((d) => setTimeout(d, 1500));
  assert.equal(asked.length, count); // nothing goes on in the background
  server.close();
  await assert.rejects(connect(connection, 60).surveys(), /No connection to the scanner/);
  assert.deepEqual(seen, ['connecting', 'online', 'lost', 'online', 'lost', 'unauthorized']);
});
