import assert from 'node:assert/strict';
import { test } from 'node:test';
import { Book, memory, newMark, type Storage } from './book.ts';
import { calls } from './calls.ts';
import { DemoScanner } from './demo.ts';
import type { ScannerLink } from './link.ts';
import { duration, type NewMark, type Status, type Survey } from './view.ts';
import { type Check, checklist, checkSummary, followedRows, kinds, nextName, notesText, readWorkflow, verdict, WORKFLOW } from './workflow.ts';

const base = new DemoScanner().status();
const now = Date.parse(base.system.time!);
const survey = (more: Partial<Survey> = {}): Survey => ({ id: 'a', name: 'Main passage 2', kind: 'continuous', segments: [{ folder: 'continousScanning_0001', first: 0, last: 9 }],
  started_at: '2026-12-29T08:00:00Z', ended_at: null, phone_started_at: null, duration_s: 50, active: false, interrupted: false, files: 10, bytes: 2e7,
  project: null, team: null, note: null, marks: [], problems: [], empty_files: 0, missing_files: 0, notes_files: [], watched: 'full', ...more });

test('checks before the start: fine, wrong and unknown are three different things', () => {
  const states = (s: Partial<Status>, w = WORKFLOW, phone = now) => Object.fromEntries(checklist({ ...base, ...s }, w, phone).map((c: Check) => [c.id, c.state]));
  assert.deepEqual([...new Set(Object.values(states({})))], ['ok']);
  assert.equal(states({ lidars: [] }).lidar, 'unknown');
  assert.equal(states({ lidars: [{ ...base.lidars[0], imu_ok: false }] }).motion, 'bad');
  assert.equal(states({ lidars: [{ ...base.lidars[0], points_ok: null }] }).lidar, 'unknown');
  assert.equal(states({ state: 'lidar_error', lidars: [] }).lidar, 'bad');
  assert.equal(states({ storage: { ...base.storage, minutes_left: 59 } }).disk, 'look');
  assert.equal(states({ storage: { ...base.storage, minutes_left: 59 } }, { ...WORKFLOW, minMinutes: 30 }).disk, 'ok');
  assert.equal(states({ storage: { ...base.storage, writable: false } }).disk, 'bad');
  assert.equal(states({ storage: { ...base.storage, minutes_left: null } }).disk, 'unknown');
  assert.equal(states({ system: { ...base.system, under_voltage: null } }).power, 'unknown');
  const noPower = states({ state: 'starting', alerts: [{ code: 'lidar_no_power', severity: 'critical', message: '', since_s: 1, lidar: null }] });
  assert.deepEqual([noPower.lidar, noPower.power], ['bad', 'bad']);
  assert.equal(states({}, WORKFLOW, now + 61_000).clock, 'look');
  assert.equal(states({ system: { ...base.system, time: undefined } }).clock, 'unknown');
  assert.match(checklist(base, WORKFLOW, now + 3 * 3600_000).at(-1)!.text, /3 hours behind/);
  assert.equal(checkSummary(checklist(base, WORKFLOW, now)).tone, 'good');
  assert.match(checkSummary(checklist({ ...base, lidars: [] }, WORKFLOW, now)).text, /not known: Lidar, Motion data/);
  assert.equal(checkSummary(checklist({ ...base, state: 'offline' }, WORKFLOW, now)).tone, 'bad');
  const asleep: Partial<Status> = { lidar_rest: 'resting', lidars: [{ serial: 'x', points_ok: null, imu_ok: null }] };
  const rests = checklist({ ...base, ...asleep }, WORKFLOW, now);
  assert.equal(checkSummary(rests).tone, 'good');
  assert.match(rests.find((c) => c.id === 'lidar')!.text, /rests/);
  const reports = (code: Status['alerts'][0]['code'], more = {}) => states({ ...more, alerts: [{ code, severity: 'critical', message: '', since_s: 1 }] });
  assert.deepEqual([reports('lidar_no_power', asleep).lidar, reports('lidar_dirty').lidar, reports('lidar_fault').lidar, reports('lidar_fault', asleep).lidar], ['bad', 'look', 'bad', 'bad']);
  assert.deepEqual([reports('lidar_voltage').power, reports('lidar_hot').heat], ['bad', 'look']);
});

test('the next name', () => {
  const names = (...n: (string | null)[]) => n.map((name) => survey({ name }));
  assert.equal(nextName(names('Main passage 2', 'Main passage 1'), ''), 'Main passage 3');
  assert.equal(nextName(names(null, 'Hall'), ''), 'Hall 2');
  assert.equal(nextName(names('A09'), ''), 'A10');
  assert.equal(nextName(names('X 1', 'x 2'), ''), 'X 3'); // never one that exists
  assert.equal(nextName(names('7'), ''), '8');
  assert.equal(nextName([], ''), '');
  assert.equal(nextName([survey({ project: 'B', name: 'P 5' }), survey({ project: 'Cave A' })], ' cave a '), 'Main passage 3');
  assert.equal(nextName([survey({ project: 'B' })], 'A'), '');
});

test('settings survive damage', () => {
  assert.deepEqual(readWorkflow(null), WORKFLOW);
  assert.deepEqual(readWorkflow('{'), WORKFLOW);
  assert.deepEqual(readWorkflow('null'), WORKFLOW);
  assert.deepEqual(readWorkflow('{"minMinutes":"x","maxClockS":5,"summary":false,"marks":[1,"A"," A ","B"],"other":1}'), { ...WORKFLOW, maxClockS: 5, summary: false, marks: ['A', 'B'] });
  assert.deepEqual(kinds(' , '), WORKFLOW.marks);
  assert.ok(kinds('x'.repeat(39) + '😀😀')[0].endsWith('😀')); // half a character could not be stored
});

test('the summary promises nothing that was not checked', () => {
  const lost = { code: 'lidar_lost', severity: 'critical', lidar: null, at_s: 5, lasted_s: 20 } as const;
  assert.equal(verdict(survey()).tone, 'good');
  assert.match(verdict(survey({ missing_files: 1, problems: [lost] })).text, /1 file is missing; Lidar silent/);
  assert.equal(verdict(survey({ problems: [{ ...lost, code: 'hot', severity: 'warning' }] })).tone, 'warning');
  assert.match(verdict(survey({ interrupted: true })).text, /last seconds/);
  assert.match(verdict(survey({ interrupted: true, segments: [...survey().segments, ...survey().segments] })).text, /2 parts/);
  for (const watched of ['none', 'limited'] as const) assert.notEqual(verdict(survey({ watched })).tone, 'good');
  assert.equal(verdict(survey({ files: 0 })).tone, 'bad');
  assert.equal(verdict(survey({ active: true })).tone, 'active');
});

test('notes to send', () => {
  const mark = { id: 'm', kind: 'Junction', text: 'left', at_s: 65, phone_time: null, place: null, folder: null, file: 13 };
  const text = notesText(survey({ project: 'Cave', note: 'wet', marks: [mark] }));
  for (const part of ['Main passage 2', 'Project: Cave', 'wet', '1:05  Junction: left', 'continousScanning_0001 0 to 9']) assert.ok(text.includes(part), part);
});

/** A scanner with these surveys, that can be out of reach. */
function scanner(...surveys: Survey[]) {
  const s = { surveys, reachable: true, sent: [] as string[], code: 200, writable: true, older: false, // older: does not know expected_name
    link: null as unknown as ScannerLink,
    marks: (n = 0) => s.surveys[n].marks.map((m) => [m.at_s, m.kind, m.text]) };
  const find = (id: string) => s.surveys.find((x) => x.id === id);
  s.link = calls(async (method, path, body) => {
    if (!s.reachable) throw new Error('No connection');
    if (path === '/v1/surveys') return { code: 200, body: JSON.stringify({ available: true, writable: s.writable, surveys: s.surveys }) };
    const [, id, mark] = /surveys\/([^/]+)(?:\/marks\/(.+))?$/.exec(path)!;
    s.sent.push(`${method} ${mark ?? id}`);
    const x = find(decodeURIComponent(id));
    if (!x) return { code: 404, body: '404: Not Found' };
    if (s.code !== 200) return { code: s.code, body: '{"error":"x","message":"No room"}' };
    if (!mark) {
      const { expected_name: expected, ...details } = JSON.parse(body!);
      if (!s.older && expected !== undefined && ![expected, details.name].includes(x.name)) return { code: 409, body: '{"error":"renamed","message":"Somebody else"}' };
      Object.assign(x, details);
    } else {
      x.marks = x.marks.filter((m) => m.id !== mark);
      if (method === 'PUT') x.marks.push({ text: null, at_s: null, phone_time: null, place: null, ...(JSON.parse(body!) as NewMark), id: mark, folder: null, file: null });
      x.marks.sort((a, b) => a.at_s! - b.at_s!);
    }
    if (!s.writable) return { code: 503, body: '{"error":"not_saved","message":"Disk"}' }; // but it has it in its memory
    return { code: 200, body: JSON.stringify(x) };
  }) as ScannerLink;
  return s;
}
const running = () => survey({ id: 'abc', active: true });
const open = (storage: Storage, changed = () => {}) => new Book(storage, 'S', changed);

test('marks made without a link are kept, sent later, and never twice', async () => {
  const s = scanner(running());
  const storage = memory();
  const book = open(storage);
  const [one, two] = [newMark('Junction', 12.34, [1, 2, 3]), newMark('Station', 5)];
  // the first even before the list was read
  await book.mark(s.link, book.running('abc'), one.id, one.mark);
  assert.deepEqual([book.unsent, s.sent.length], [1, 0]);
  s.reachable = false;
  await book.mark(s.link, book.running('abc'), two.id, two.mark);
  await book.mark(null, book.running('abc'), one.id, { ...one.mark, text: 'left' });
  assert.equal(book.unsent, 2);
  assert.deepEqual(book.marks(book.running('abc')).map((m) => [m.kind, m.text]), [['Station', null], ['Junction', 'left']]);

  const again = open(storage); // the app was closed meanwhile
  await again.load();
  s.reachable = true;
  await again.refresh(s.link);
  assert.deepEqual([again.unsent, again.pages()[0].here, again.pages()[0].survey.marks.length], [0, true, 2]);
  assert.deepEqual(s.marks(), [[5, 'Station', null], [12.3, 'Junction', 'left']]);
  await again.refresh(s.link);
  assert.equal(s.sent.length, 2);
  const page = again.running('abc');
  await again.mark(s.link, page, two.id, null);
  assert.equal(again.marks(page).length, 1);

  assert.equal(await again.addPicture(page, 'data:x'), true);
  const last = open(storage);
  await last.load();
  assert.deepEqual([await last.picture(page), last.pages()[0].survey.marks.length, last.unsent, last.pages()[0].here], ['data:x', 1, 0, false]);
  await last.forget(page);
  assert.deepEqual(await storage.getAllKeys(), []);
});

test('nothing goes to a recording with the same folder on another stick', async () => {
  const folder = { id: 'continousScanning_0001-0' };
  const old = { id: 'old', kind: 'Note', text: null, at_s: 1, phone_time: null, place: null, folder: null, file: null };
  const [caveA, caveB] = [survey({ ...folder, name: 'Cave A', marks: [old] }), survey({ ...folder, name: 'Cave B', started_at: '2026-12-30T08:00:00Z' })];
  const s = scanner(caveA);
  const book = open(memory());
  await book.refresh(s.link);
  const a = book.pages()[0].key;
  s.surveys = [caveB]; // another stick; the app has not noticed yet
  const { id, mark } = newMark('Note', 1);
  await book.mark(s.link, a, id, mark);
  await book.mark(s.link, a, 'old', null);
  await assert.rejects(book.describe(s.link, a, { note: 'x' }), /not in the scanner/);
  assert.deepEqual([s.sent, book.unsent, caveB.marks.length], [[], 2, 0]);
  assert.deepEqual(book.pages().map((p) => [p.survey.name, p.here, p.waiting, p.survey.marks.length]), [['Cave B', true, 0, 0], ['Cave A', false, 2, 1]]);
  s.surveys = [caveA];
  await book.refresh(s.link);
  assert.deepEqual([book.unsent, caveA.marks.map((m) => m.id)], [0, [id]]);
});

test('a scanner with older software: nothing breaks, and what it does not keep is said', async () => {
  const { marks: _m, problems: _p, notes_files: _n, project: _q, team: _t, note: _o, watched: _w, ...older } = survey();
  const link = { ...calls(async (method, path) => (path.includes('/marks/') ? { code: 404, body: '404: Not Found' }
    : { code: 200, body: JSON.stringify(method === 'GET' ? { available: true, writable: true, surveys: [older] } : older) })) } as ScannerLink;
  const book = open(memory());
  await book.refresh(link);
  const page = book.pages()[0];
  assert.ok(notesText(page.survey) && verdict(page.survey).tone !== 'good');
  await assert.rejects(book.describe(link, page.key, { name: 'Main passage 2', note: 'wet' }), /too old to keep: note/);
  const { id, mark } = newMark('Note', 1);
  await book.mark(link, page.key, id, mark);
  assert.equal(book.unsent, 1);
  await assert.rejects(link.mark('a', 'b', mark), /The scanner answered 404/);
});

test('what the scanner will never take is not sent again', async () => {
  const s = scanner(running());
  const book = open(memory());
  await book.refresh(s.link);
  s.code = 400;
  const { id, mark } = newMark('Note', 1);
  await book.mark(s.link, book.running('abc'), id, mark);
  await book.refresh(s.link);
  assert.deepEqual([s.sent.length, book.unsent, book.pages()[0].refused, book.pages()[0].survey.marks.length], [1, 0, 'No room', 1]);
});

test('a text changed while the mark is being sent is sent too', async () => {
  const s = scanner(running());
  const book = open(memory());
  await book.refresh(s.link);
  const page = book.running('abc');
  const { id, mark } = newMark('Note', 1);
  let first = true;
  const link: ScannerLink = { ...s.link, mark: async (...a) => {
    if (first) { first = false; await book.mark(link, page, id, { ...mark, text: 'later' }); }
    return s.link.mark(...a);
  } };
  await book.mark(link, page, id, mark);
  assert.equal(book.marks(page)[0].text, 'later');
  await book.send(link);
  assert.deepEqual([s.marks(), book.unsent], [[[1, 'Note', 'later']], 0]);
});

test('a full phone: pictures make room for marks, and what is not safe is said', async () => {
  const s = scanner(running());
  const inner = memory();
  let room = Infinity;
  const storage: Storage = { ...inner, setItem: async (k, v) => {
    const others = await Promise.all((await inner.getAllKeys()).filter((x) => x !== k).map(async (x) => (await inner.getItem(x))!.length));
    if (others.reduce((a, b) => a + b, v.length) > room) throw new Error('full');
    await inner.setItem(k, v);
  } };
  const book = open(storage);
  await book.refresh(s.link);
  const page = book.running('abc');
  await book.addPicture(page, 'x'.repeat(5000));
  room = 5000;
  const [one, two] = [newMark('Note', 1), newMark('Note', 2)];
  await book.mark(null, page, one.id, one.mark);
  assert.deepEqual([book.unsafe, await book.picture(page)], [0, null]);
  room = 10;
  await book.mark(null, page, two.id, two.mark);
  assert.deepEqual([book.unsafe, book.full, book.unsent], [1, true, 2]);
  await book.send(s.link);
  assert.deepEqual([book.unsafe, book.unsent, s.marks().length], [0, 0, 2]);
});

test('a phone that keeps nothing: a mark does not cost every picture', async () => {
  const s = scanner(running(), survey({ id: 'b', started_at: '2026-12-28T08:00:00Z' }));
  const inner = memory();
  let broken = false;
  const book = open({ ...inner, setItem: async (k, v) => { if (broken) throw new Error('broken'); await inner.setItem(k, v); } });
  await book.refresh(s.link);
  const [one, two] = book.pages().map((p) => p.key);
  for (const page of [one, two]) await book.addPicture(page, 'x'.repeat(5000));
  broken = true;
  const { id, mark } = newMark('Note', 1);
  await book.mark(null, one, id, mark);
  assert.deepEqual([book.unsafe, !!(await book.picture(one)), !!(await book.picture(two))], [1, true, false]); // the oldest was worth a try
});

test('marks made before the stored ones are read, and after another scanner was chosen', async () => {
  const s = scanner(running());
  const storage = memory();
  const before = open(storage);
  await before.mark(null, before.running('abc'), 'a', newMark('Note', 1).mark);
  const book = open(storage);
  const loading = book.load();
  await book.mark(null, book.running('abc'), 'b', newMark('Note', 2).mark);
  await loading;
  assert.equal(book.unsent, 2);
  book.close();
  await book.refresh(s.link);
  assert.deepEqual(s.sent, []);
  const next = open(storage);
  await next.load();
  assert.equal(next.unsent, 2);
});

test('what the calculation followed is told honestly', () => {
  const s = survey({ duration_s: 300 });
  const f = { survey: s.id, walkedM: 84.4, losses: 0, sinceS: 3, untilS: 298, anew: 0 };
  const text = (over: object) => followedRows({ ...f, ...over }, s).map((r) => `${r.name} ${r.value}`).join('; ');
  assert.equal(text({}), 'Walked about 84 m; Tracking not lost');
  assert.equal(text({ losses: 2 }), 'Walked about 84 m; Tracking lost 2 times');
  assert.equal(text({ untilS: 100 }), `Walked at least 84 m; Tracking not lost; Followed ${duration(3)} to ${duration(100)}`);
  assert.match(text({ anew: 1 }), /begun again once$/);
  assert.equal(text({ sinceS: null, untilS: null }), '');
  assert.deepEqual(followedRows(null, s), []);
  assert.match(notesText(s, f), /Walked: about 84 m/);
  assert.doesNotMatch(notesText(s), /Walked/);
});

test('a mark gets its place later when the phone is behind, and keeps it', async () => {
  const b = new Book(memory(), 'x', () => {});
  const { id, mark } = newMark('Junction', 5);
  const set = Date.parse(mark.phone_time!);
  await b.mark(null, 'page', id, mark);
  const old = newMark('Note', 1);
  await b.mark(null, 'page', old.id, { ...old.mark, phone_time: new Date(set - 3600_000).toISOString() });
  const asked: number[] = [];
  await b.findPlaces(null, 'page', () => null, set + 2000);
  await b.findPlaces(null, 'page', (ms) => { asked.push(ms); return [1, 2, 3]; }, set + 4000);
  assert.deepEqual(asked, [set], 'the time of the mark, and not for an old one');
  await b.mark(null, 'page', id, { ...mark, text: 'typed meanwhile' }); // the screen does not know the place
  assert.deepEqual(b.marks('page').map((m) => [m.kind, m.text, m.place]), [['Note', null, null], ['Junction', 'typed meanwhile', [1, 2, 3]]]);
});

test('looking for places neither brings back what was removed nor touches the marks of others', async () => {
  const slow = memory();
  const keep = slow.setItem;
  slow.setItem = async (k, v) => { await new Promise((done) => setTimeout(done, 20)); await keep(k, v); };
  const b = new Book(slow, 'x', () => {});
  const [one, two, three] = [newMark('Junction', 1), newMark('Station', 2), newMark('Note', 3)];
  for (const m of [one, two, three]) await b.mark(null, 'page', m.id, m.mark);
  const looking = b.findPlaces(null, 'page', () => [1, 2, 3]);
  const typing = b.mark(null, 'page', two.id, { ...two.mark, text: 'typed' });
  const removing = b.mark(null, 'page', three.id, null);
  await Promise.all([looking, typing, removing]);
  assert.deepEqual(b.marks('page').map((m) => [m.kind, m.text, !!m.place]), [['Junction', null, true], ['Station', 'typed', true]]);
  // set without a link, and then the app was closed
  const offline = newMark('Problem', 4);
  await b.mark(null, 'page', offline.id, offline.mark);
  const again = new Book(slow, 'x', () => {});
  await again.load();
  await again.findPlaces(null, 'page', () => [4, 5, 6]);
  assert.deepEqual(again.marks('page').find((m) => m.id === offline.id)?.place, [4, 5, 6]);
  // one that another phone has sent to the scanner
  const theirs = survey({ marks: [{ id: 'theirs', kind: 'Note', text: null, at_s: 5, phone_time: new Date().toISOString(), place: null, folder: null, file: null }] });
  await again.refresh({ surveys: async () => ({ available: true, writable: true, surveys: [theirs] }) } as unknown as ScannerLink);
  await again.findPlaces(null, again.pages()[0].key, () => assert.fail('asked for the mark of another one'));
  assert.equal(again.marks(again.pages()[0].key)[0].place, null);
});

const NAMED = { id: 'n1', name: 'Hall' };
const shown = (b: Book) => { const { survey: x, renamed: r } = b.pages()[0]; return [x.name, r && r.old, r?.asks ?? false]; };

test('a new name given without the scanner is kept, shown, and sent later by itself', async () => {
  const s = scanner(survey(NAMED));
  const storage = memory();
  const first = open(storage);
  await first.refresh(s.link);
  await first.rename(null, first.pages()[0].key, '  Great hall ');
  const book = open(storage); // the app was closed meanwhile
  await book.load();
  assert.deepEqual([shown(book), book.pages()[0].here, book.unsentNames, s.sent], [['Great hall', 'Hall', false], false, 1, []]);
  assert.ok(notesText(book.pages()[0].survey).startsWith('Great hall\n'));
  s.reachable = false;
  await book.refresh(s.link);
  assert.deepEqual(shown(book), ['Great hall', 'Hall', false]);
  s.reachable = true;
  await book.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, s.sent, shown(book), book.unsentNames], ['Great hall', ['PUT n1'], ['Great hall', null, false], 0]);
  await book.refresh(s.link);
  const last = open(storage);
  await last.load();
  assert.deepEqual([s.sent.length, shown(last), last.unsentNames], [1, ['Great hall', null, false], 0]);
});

test('with the scanner a name is changed there at once, and an empty one is not taken', async () => {
  const s = scanner(survey(NAMED), survey({ id: 'n2', name: null, started_at: '2026-12-28T08:00:00Z' }));
  const book = open(memory());
  await book.refresh(s.link);
  const [one, two] = book.pages().map((p) => p.key);
  await book.rename(s.link, one, 'Lake');
  assert.deepEqual([s.surveys[0].name, shown(book)], ['Lake', ['Lake', null, false]]);
  for (const empty of ['', '   ']) await assert.rejects(book.rename(s.link, one, empty), /enter a name/);
  await assert.rejects(book.rename(s.link, 'gone|', 'x'), /no longer/);
  await book.rename(s.link, one, 'Lake'); // the same
  assert.deepEqual(s.sent, ['PUT n1']);
  await book.rename(null, two, 'Named later'); // had none
  assert.deepEqual([book.pages()[1].survey.name, book.pages()[1].renamed?.old], ['Named later', null]);
  await book.send(s.link);
  assert.deepEqual([s.surveys[1].name, book.pages()[1].renamed], ['Named later', null]);
});

test('a name that somebody else changed on the scanner is not replaced without asking', async () => {
  for (const mine of [true, false]) {
    const s = scanner(survey(NAMED));
    const storage = memory();
    const book = open(storage);
    await book.refresh(s.link);
    const page = book.pages()[0].key;
    await book.rename(null, page, 'Mine');
    s.surveys[0].name = 'Theirs';
    await book.refresh(s.link);
    await book.refresh(s.link);
    assert.deepEqual([s.sent, shown(book), book.unsentNames], [[], ['Mine', 'Theirs', true], 0]);
    await book.describe(s.link, page, { name: 'Mine', note: 'wet' }); // the form shows the name, too
    assert.deepEqual([s.surveys[0].name, s.surveys[0].note, shown(book)[2]], ['Theirs', 'wet', true]);
    s.sent = [];
    s.reachable = false; // the answer needs no link
    await book.chooseName(null, page, mine, 'Theirs');
    const again = open(storage);
    await again.load();
    assert.deepEqual(shown(again), mine ? ['Mine', 'Theirs', false] : ['Theirs', null, false]);
    s.reachable = true;
    await again.refresh(s.link);
    assert.deepEqual([s.surveys[0].name, s.sent.length, again.pages()[0].renamed], [mine ? 'Mine' : 'Theirs', mine ? 1 : 0, null]);
  }
});

test('a name changed on the scanner after the answer is asked about again, and the same name there is no question', async () => {
  const s = scanner(survey(NAMED));
  const book = open(memory());
  await book.refresh(s.link);
  const page = book.pages()[0].key;
  await book.rename(null, page, 'Mine');
  s.surveys[0].name = 'Theirs';
  await book.refresh(s.link);
  s.surveys[0].name = null; // taken away
  await book.chooseName(s.link, page, true, 'Theirs');
  assert.deepEqual([s.sent, shown(book)], [[], ['Mine', null, true]]);
  s.surveys[0].name = 'Mine'; // the other one agrees
  await book.refresh(s.link);
  assert.deepEqual([s.sent, shown(book), book.unsentNames], [['PUT n1'], ['Mine', null, false], 0]);
});

test('a name that the scanner could not write is sent again, also when its list shows it', async () => {
  const s = scanner(survey(NAMED));
  const storage = memory();
  const book = open(storage);
  await book.refresh(s.link);
  s.writable = false;
  await book.rename(s.link, book.pages()[0].key, 'Lake');
  await book.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, shown(book)[0], book.unsentNames], ['Lake', 'Lake', 1]);
  Object.assign(s, { writable: true });
  s.surveys[0].name = 'Hall'; // switched off before it was written
  const again = open(storage);
  await again.load();
  await again.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, shown(again), again.unsentNames], ['Lake', ['Lake', null, false], 0]);

  const deaf: ScannerLink = { ...s.link, describe: async () => ({ ...s.surveys[0] }) }; // says yes and does nothing
  await again.rename(deaf, again.pages()[0].key, 'Pit');
  assert.deepEqual([shown(again), again.unsentNames], [['Pit', 'Lake', false], 1]);
  await again.rename(s.link, again.pages()[0].key, 'Pit \ud83d'); // half a character, which would come back as another one
  assert.deepEqual([s.surveys[0].name, again.unsentNames], ['Pit', 0]);
});

test('two phones at the same moment: the second one is asked', async () => {
  for (const older of [false, true]) {
    const s = scanner(survey({ ...NAMED, name: null }));
    s.older = older;
    const book = open(memory());
    await book.refresh(s.link);
    const page = book.pages()[0].key;
    const slow: ScannerLink = { ...s.link, describe: (...a) => { s.surveys[0].name = 'Theirs'; return s.link.describe(...a); } }; // after the list was read
    await book.rename(slow, page, 'Mine');
    assert.deepEqual([s.surveys[0].name, shown(book)], older ? ['Mine', ['Mine', null, false]] : ['Theirs', ['Mine', 'Theirs', true]]);
    if (older) continue;
    await book.refresh(s.link);
    assert.equal(s.sent.length, 1);
    await book.chooseName(s.link, page, true, 'Theirs');
    assert.deepEqual([s.surveys[0].name, book.pages()[0].renamed], ['Mine', null]);
  }
});

test('another name typed into the form replaces one that waits', async () => {
  for (const [typed, there] of [['Pit', 'Pit'], [' ', null]]) {
    const s = scanner(survey(NAMED));
    const book = open(memory());
    await book.refresh(s.link);
    const page = book.pages()[0].key;
    await book.rename(null, page, 'Lake');
    await book.describe({ ...s.link, describe: async (id, d) => s.link.describe(id, { ...d, name: d.name?.trim() || null as any }) }, page, { name: typed!, note: 'wet' });
    await book.refresh(s.link);
    assert.deepEqual([s.surveys[0].name, s.sent.length, shown(book), book.newName(page)], [there, 1, [there, null, false], null]);
  }
});

test('the form saves the other texts while the name is refused, and does not call it saved', async () => {
  const s = scanner(survey(NAMED));
  const book = open(memory());
  await book.refresh(s.link);
  const page = book.pages()[0].key;
  s.code = 400;
  await book.rename(s.link, page, 'Bad');
  s.code = 200;
  await book.describe(s.link, page, { name: 'Bad', note: 'wet' });
  assert.deepEqual([s.surveys[0].name, s.surveys[0].note, book.newName(page)], ['Hall', 'wet', 'Bad']);
});

test('a list asked for before a change does not bring the old state back', async () => {
  const s = scanner(survey(NAMED), survey({ id: 'n2', name: 'Pit', started_at: '2026-12-28T08:00:00Z' }));
  const book = open(memory());
  await book.refresh(s.link);
  const page = book.pages()[0].key;
  const { id, mark } = newMark('Note', 1);
  let give = () => {};
  const late: ScannerLink = { ...s.link, surveys: async () => {
    const list = structuredClone(await s.link.surveys());
    await new Promise<void>((done) => { give = done; });
    return list;
  } };
  for (const change of [() => book.rename(s.link, page, 'Lake'), () => book.describe(s.link, page, { note: 'wet' }), () => book.mark(s.link, page, id, mark)]) {
    const reading = book.refresh(late);
    await new Promise(setImmediate);
    s.surveys[1].files = 11; // the others are taken from it
    await change();
    const after = structuredClone(book.pages()[0].survey);
    give();
    await reading;
    assert.deepEqual([book.pages()[0].survey, book.pages().map((p) => p.here)], [after, [true, true]]);
  }
  assert.deepEqual([book.pages()[0].survey.name, book.pages()[0].survey.note, book.marks(page).length, book.pages()[1].survey.files], ['Lake', 'wet', 1, 11]);
  s.surveys[0].name = 'Theirs';
  await book.refresh(s.link);
  assert.equal(book.pages()[0].survey.name, 'Theirs'); // a newer list counts again
});

test('renamed twice before it is sent, or while it is sent, or when the answer was lost: no false question', async () => {
  const s = scanner(survey(NAMED));
  const book = open(memory());
  await book.refresh(s.link);
  const page = book.pages()[0].key;
  await book.rename(null, page, 'B');
  await book.rename(null, page, 'C');
  await book.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, s.sent.length], ['C', 1]);

  let once = true;
  const meanwhile: ScannerLink = { ...s.link, describe: async (...a) => {
    if (once) { once = false; await book.rename(meanwhile, page, 'E'); }
    return s.link.describe(...a);
  } };
  await book.rename(meanwhile, page, 'D');
  assert.deepEqual([s.surveys[0].name, shown(book), book.unsentNames], ['E', ['E', null, false], 0]);

  const silent: ScannerLink = { ...s.link, describe: async (...a) => { await s.link.describe(...a); throw new Error('No connection'); } };
  await book.rename(silent, page, 'F'); // arrived, but nobody said so
  assert.deepEqual([s.surveys[0].name, shown(book)], ['F', ['F', 'E', false]]);
  await book.rename(null, page, 'G');
  await book.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, shown(book)], ['G', ['G', null, false]]);
  await book.rename(silent, page, 'H');
  await book.rename(null, page, 'G'); // back to what it was
  assert.equal(book.pages()[0].renamed, null);
  await book.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, book.unsentNames], ['G', 0]);
});

test('a new name does not go to a recording with the same folder on another stick', async () => {
  const folder = { id: 'continousScanning_0001-0' };
  const [caveA, caveB] = [survey({ ...folder, name: null }), survey({ ...folder, name: null, started_at: '2026-12-30T08:00:00Z' })];
  const s = scanner(caveA);
  const book = open(memory());
  await book.refresh(s.link);
  const a = book.pages()[0].key;
  s.surveys = [caveB]; // the app has not noticed yet
  await book.rename(s.link, a, 'Cave A');
  assert.deepEqual([s.sent, caveB.name], [[], null]);
  await book.refresh(s.link);
  assert.deepEqual(book.pages().map((p) => [p.survey.name, p.here]), [[null, true], ['Cave A', false]]);
  s.surveys = [caveA];
  await book.refresh(s.link);
  assert.deepEqual([caveA.name, caveB.name, book.unsentNames], ['Cave A', null, 0]);
});

test('a refused name is not sent for ever, one without an answer is', async () => {
  const s = scanner(survey(NAMED));
  const storage = memory();
  const first = open(storage);
  await first.refresh(s.link);
  const page = first.pages()[0].key;
  s.code = 400;
  await first.rename(s.link, page, 'Bad');
  const book = open(storage); // the app was closed meanwhile
  await book.load();
  await book.refresh(s.link);
  assert.deepEqual([s.sent.length, book.unsentNames, book.pages()[0].renamed?.refused, book.pages()[0].survey.name], [1, 0, 'No room', 'Bad']);
  s.code = 500;
  await book.rename(s.link, page, 'Good');
  await book.send(s.link);
  assert.deepEqual([s.sent.length, book.unsentNames], [3, 1]);
  s.code = 200;
  await book.send(s.link);
  assert.deepEqual([s.surveys[0].name, book.unsentNames], ['Good', 0]);
});

test('a running recording, a closed book, and a survey removed from the phone', async () => {
  const s = scanner(running());
  const storage = memory();
  const book = open(storage);
  await book.refresh(s.link);
  const page = book.running('abc');
  await book.rename(null, page, 'While it runs');
  assert.equal(book.newName(page), 'While it runs');
  const { id, mark } = newMark('Note', 1);
  await book.mark(null, page, id, mark);
  book.close(); // another scanner was chosen
  await book.refresh(s.link);
  await book.rename(s.link, page, 'While it runs 2');
  assert.deepEqual(s.sent, []);
  const next = open(storage);
  await next.load();
  Object.assign(s.surveys[0], { active: false, duration_s: 60 }); // ended meanwhile
  await next.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, s.surveys[0].marks.length, next.newName(page)], ['While it runs 2', 1, null]);

  await next.rename(null, page, 'Removed');
  await next.forget(page);
  assert.deepEqual([await storage.getAllKeys(), next.unsentNames], [[], 0]);
  await next.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, shown(next)], ['While it runs 2', ['While it runs 2', null, false]]);
});

test('a full phone: a name costs no picture, and one that is not safe is said', async () => {
  const s = scanner(survey(NAMED));
  const inner = memory();
  let full = false;
  const book = open({ ...inner, setItem: async (k, v) => { if (full) throw new Error('full'); await inner.setItem(k, v); } });
  await book.refresh(s.link);
  const page = book.pages()[0].key;
  await book.addPicture(page, 'data:x');
  full = true;
  await book.rename(null, page, 'C');
  assert.deepEqual([shown(book)[0], book.pages()[0].renamed?.unsafe, book.full, await book.picture(page)], ['C', true, true, 'data:x']);
  full = false;
  await book.send(s.link);
  assert.deepEqual([s.surveys[0].name, book.full], ['C', false]);
});

test('a name given before the stored one was read', async () => {
  const s = scanner(survey(NAMED));
  const storage = memory();
  const before = open(storage);
  await before.refresh(s.link);
  const page = before.pages()[0].key;
  const silent: ScannerLink = { ...s.link, describe: async (...a) => { await s.link.describe(...a); throw new Error('No connection'); } };
  await before.rename(silent, page, 'B'); // it arrived, which this phone does not know
  s.surveys[0].name = 'Hall'; // what the slow answer to the next list says
  const book = open(storage);
  await book.refresh(s.link).catch(() => {});
  s.surveys[0].name = 'B';
  const loading = book.load();
  await book.rename(null, page, 'C');
  await loading;
  await book.refresh(s.link);
  assert.deepEqual([s.surveys[0].name, book.unsentNames], ['C', 0]);
});
