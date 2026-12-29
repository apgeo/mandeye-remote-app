import assert from 'node:assert/strict';
import { test } from 'node:test';
import { Book, memory, newMark } from './book.ts';
import { DemoScanner } from './demo.ts';
import type { ScannerLink } from './link.ts';
import type { Status, Survey } from './view.ts';
import { type Check, checklist, checkSummary, kinds, nextName, notesText, readWorkflow, verdict, WORKFLOW } from './workflow.ts';

const base = new DemoScanner().status();
const now = Date.parse(base.system.time!);
const survey = (more: Partial<Survey> = {}): Survey => ({ id: 'a', name: 'Main passage 2', kind: 'continuous', segments: [{ folder: 'continousScanning_0001', first: 0, last: 9 }],
  started_at: '2026-12-29T08:00:00Z', ended_at: null, phone_started_at: null, duration_s: 50, active: false, interrupted: false, files: 10, bytes: 2e7,
  project: null, team: null, note: null, marks: [], problems: [], empty_files: 0, missing_files: 0, notes_files: [], ...more });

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
  assert.equal(states({}, WORKFLOW, now + 61_000).clock, 'look');
  assert.equal(states({ system: { ...base.system, time: undefined } }).clock, 'unknown');
  assert.match(checklist(base, WORKFLOW, now + 3 * 3600_000).at(-1)!.text, /3 hours behind/);
  assert.equal(checkSummary(checklist(base, WORKFLOW, now)).tone, 'good');
  assert.match(checkSummary(checklist({ ...base, lidars: [] }, WORKFLOW, now)).text, /not known: Lidar, Motion data/);
  assert.equal(checkSummary(checklist({ ...base, state: 'offline' }, WORKFLOW, now)).tone, 'bad');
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
});

test('the summary promises nothing that was not checked', () => {
  const lost = { code: 'lidar_lost', severity: 'critical', lidar: null, at_s: 5, lasted_s: 20 } as const;
  assert.equal(verdict(survey()).tone, 'good');
  assert.match(verdict(survey({ missing_files: 1, problems: [lost] })).text, /1 file is missing; Lidar silent/);
  assert.equal(verdict(survey({ problems: [{ ...lost, code: 'hot', severity: 'warning' }] })).tone, 'warning');
  assert.equal(verdict(survey({ interrupted: true })).tone, 'warning');
  assert.equal(verdict(survey({ files: 0 })).tone, 'bad');
  assert.equal(verdict(survey({ active: true })).tone, 'active');
});

test('notes to send', () => {
  const mark = { id: 'm', kind: 'Junction', text: 'left', at_s: 65, phone_time: null, place: null, folder: null, file: 13 };
  const text = notesText(survey({ project: 'Cave', note: 'wet', marks: [mark] }));
  for (const part of ['Main passage 2', 'Project: Cave', 'wet', '1:05  Junction: left', 'continousScanning_0001 0 to 9']) assert.ok(text.includes(part), part);
});

test('marks made without a link are kept, sent later, and never twice', async () => {
  const scanner = new DemoScanner();
  await scanner.command('start', { name: 'Hall' });
  const id = (await scanner.surveys()).surveys[0].id;
  const storage = memory();
  let reachable = true;
  const sent: string[] = [];
  const guard = <T>(f: () => Promise<T>) => (reachable ? f() : Promise.reject(new Error('No connection')));
  const link = {
    surveys: () => guard(() => scanner.surveys()), describe: (i: string, d: object) => guard(() => scanner.describe(i, d)),
    mark: (...a: Parameters<ScannerLink['mark']>) => guard(() => { sent.push(a[1]); return scanner.mark(...a); }), unmark: (...a: Parameters<ScannerLink['unmark']>) => guard(() => scanner.unmark(...a)),
  } as unknown as ScannerLink;
  const book = new Book(storage, 'S', () => {});
  await book.refresh(link);

  reachable = false;
  const [one, two] = [newMark('Junction', 12.34, [1, 2, 3]), newMark('Station', 5)];
  await book.mark(null, id, one.id, one.mark);
  await book.mark(link, id, two.id, two.mark);
  await book.mark(null, id, one.id, { ...one.mark, text: 'left' });
  assert.equal(book.unsent, 2);
  assert.deepEqual(book.marks(id).map((m) => [m.kind, m.text]), [['Station', null], ['Junction', 'left']]);

  const again = new Book(storage, 'S', () => {}); // the app was closed meanwhile
  await again.load();
  assert.equal(again.pages()[0].here, false);
  assert.equal(again.pages()[0].waiting, 2);
  reachable = true;
  await again.refresh(link);
  assert.deepEqual([again.unsent, again.pages()[0].here, again.pages()[0].survey.marks.length], [0, true, 2]);
  assert.deepEqual((await scanner.surveys()).surveys[0].marks.map((m) => [m.at_s, m.text, m.place]), [[5, null, null], [12.3, 'left', [1, 2, 3]]]);
  await again.refresh(link);
  assert.equal(sent.length, 2);
  await again.mark(link, id, two.id, null);
  assert.equal(again.marks(id).length, 1);

  assert.equal(await again.addPicture(id, 'data:x'), true);
  const last = new Book(storage, 'S', () => {});
  await last.load();
  assert.equal(await last.picture(last.pages()[0].key), 'data:x');
  assert.equal(last.pages()[0].survey.marks.length, 1);
  await last.forget(last.pages()[0].key);
  assert.equal((await storage.getAllKeys()).filter((k) => k !== 'marks-to-send').length, 0);
});

test('a text changed while the mark is being sent is sent too; a full phone is said', async () => {
  const scanner = new DemoScanner();
  await scanner.command('start');
  const id = (await scanner.surveys()).surveys[0].id;
  const book: Book = new Book({ ...memory(), setItem: async () => { throw new Error('full'); } }, '', () => {});
  const { id: m, mark } = newMark('Note', 1);
  let first = true;
  const link = { surveys: () => scanner.surveys(), unmark: scanner.unmark.bind(scanner), mark: async (...a: Parameters<ScannerLink['mark']>) => {
    if (first) { first = false; await book.mark(link, id, m, { ...mark, text: 'later' }); }
    return scanner.mark(...a);
  } } as unknown as ScannerLink;
  await book.mark(link, id, m, mark);
  assert.equal(book.marks(id)[0].text, 'later');
  await book.send(link);
  assert.equal((await scanner.surveys()).surveys[0].marks[0].text, 'later');
  assert.deepEqual([book.unsent, book.full], [0, true]);
});
