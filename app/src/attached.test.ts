import assert from 'node:assert/strict';
import { test } from 'node:test';
import { countText } from './attached.ts';
import { Book, memory, newMark, type Storage } from './book.ts';
import { Refused } from './calls.ts';
import { DemoScanner } from './demo.ts';
import type { ScannerLink } from './link.ts';
import type { Mark, Survey } from './view.ts';

/** A scanner with one survey, "s". */
function scanner() {
  const survey = { id: 's', name: null, kind: 'continuous', segments: [], started_at: '2026-12-30T08:00:00Z', active: true, marks: [] as Mark[] } as unknown as Survey;
  const x = { survey, asked: [] as string[], fail: null as Error | null, before: async () => {}, here: true, link: null as unknown as ScannerLink };
  const answer = () => structuredClone(survey);
  const change = async (what: string, mark: string, use: (m: Mark) => void) => {
    x.asked.push(what);
    await x.before();
    if (x.fail) throw x.fail;
    const m = survey.marks.find((i) => i.id === mark);
    if (!m) throw new Refused(404, 'No such mark');
    use(m);
    return answer();
  };
  x.link = {
    surveys: async () => ({ available: true, writable: true, surveys: x.here ? [answer()] : [] }),
    mark: async (_: string, id: string, m: object) => {
      const old = survey.marks.find((i) => i.id === id);
      survey.marks = [...survey.marks.filter((i) => i !== old), { folder: null, file: null, media: old?.media ?? [], ...m, id } as Mark];
      return answer();
    },
    unmark: async (_: string, id: string) => { survey.marks = survey.marks.filter((m) => m.id !== id); return answer(); },
    attach: (_: string, mark: string, name: string) => change(`+${name}`, mark, (m) => { m.media = [...(m.media ?? []).filter((i) => i.name !== name), { name, type: 'picture', path: `notes/x/media/${name}`, bytes: 1 }]; }),
    detach: (_: string, mark: string, name: string) => change(`-${name}`, mark, (m) => { m.media = m.media?.filter((i) => i.name !== name); }),
  } as unknown as ScannerLink;
  return x;
}
function open(storage: Storage = memory()) {
  const removed: string[] = [];
  const book = new Book(storage, 'S', () => {}, async (name) => void removed.push(name));
  return { book, removed, storage };
}
const PICTURE = { type: 'picture', bytes: 1 } as const;

test('a picture follows its mark, also when both were made before the recording was read', async () => {
  const s = scanner();
  const { book, storage } = open();
  const { id, mark } = newMark('Junction', 5);
  const early = book.running('s');
  await book.mark(null, early, id, mark);
  await book.attach(early, id, { name: 'a.jpg', ...PICTURE });
  assert.deepEqual([book.media.waiting(), book.mediaToSend, book.media.of(early, id).length], [1, 0, 1]);
  await book.sendMedia(s.link);
  assert.deepEqual(s.asked, []);
  await book.refresh(s.link);
  const page = book.running('s');
  assert.notEqual(page, early);
  await book.attach(early, id, { name: 'b.jpg', ...PICTURE }); // was being taken meanwhile
  assert.deepEqual([book.media.of(early, id).length, book.media.of(page, id).length, book.pages()[0].media], [0, 2, 2]);

  const again = open(storage); // the app was closed before anything was sent
  await again.book.load();
  await again.book.refresh(s.link);
  assert.equal(again.book.mediaToSend, 2);
  await again.book.sendMedia(s.link);
  assert.deepEqual([s.asked, again.book.media.waiting(), again.book.pages()[0].media], [['+a.jpg', '+b.jpg'], 0, 0]);
  assert.equal(again.book.media.of(page, id).length, 2); // still on the phone
  await again.book.sendMedia(s.link);
  assert.equal(s.asked.length, 2);
  await again.book.mark(s.link, page, id, { ...mark, text: 'left' });
  assert.equal(again.book.marks(page)[0].media?.length, 2);
});

/** With one mark that is on the scanner. */
async function ready() {
  const s = scanner();
  const o = open();
  const { id, mark } = newMark('Junction', 5);
  await o.book.refresh(s.link);
  const page = o.book.running('s');
  await o.book.mark(s.link, page, id, mark);
  return { s, ...o, id, page };
}

test('without a link, or while the scanner is busy, it waits; what is refused for good is not sent again', async () => {
  const { s, book, id, page } = await ready();
  for (const name of ['a.jpg', 'b.jpg']) await book.attach(page, id, { name, ...PICTURE });
  s.fail = new Error('No connection');
  await book.sendMedia(s.link);
  assert.deepEqual([s.asked, book.media.waiting(), book.media.trouble], [['+a.jpg'], 2, null]);
  s.fail = new Refused(503, 'No room');
  await book.sendMedia(s.link);
  assert.deepEqual([s.asked.length, book.media.waiting(), book.media.trouble], [2, 2, 'No room']);
  s.fail = new Refused(400, 'Too large');
  await book.sendMedia(s.link);
  assert.deepEqual([s.asked.length, book.media.waiting(), book.media.onlyHere(page), book.media.of(page, id)[0].refused], [4, 0, 2, 'Too large']);
  s.fail = null;
  await book.sendMedia(s.link);
  assert.equal(s.asked.length, 4);
});

test('what is removed is removed everywhere, whatever happens at the same time', async () => {
  const { s, book, id, page, removed, storage } = await ready();
  await book.attach(page, id, { name: 'a.jpg', ...PICTURE });
  s.before = () => book.media.remove(page, id, 'a.jpg'); // while it is sent
  await book.sendMedia(s.link);
  s.before = async () => {};
  assert.deepEqual([removed, book.media.of(page, id).length, book.media.waiting()], [['a.jpg'], 0, 1]);
  assert.equal(book.media.isGone('a.jpg'), true);
  await book.sendMedia(s.link);
  assert.deepEqual([s.survey.marks[0].media, book.media.waiting()], [[], 0]);
  assert.deepEqual((await storage.getAllKeys()).filter((k) => k.startsWith('media:')), []);

  await book.attach(page, id, { name: 'b.jpg', ...PICTURE });
  await book.mark(s.link, page, id, null); // the mark with it
  assert.deepEqual([removed, book.media.waiting()], [['a.jpg', 'b.jpg'], 0]);
  await book.attach(page, id, { name: 'c.jpg', ...PICTURE }); // was still being taken
  assert.deepEqual([removed.at(-1), book.media.waiting()], ['c.jpg', 0]);
});

test('a mark removed by another phone does not take away what exists only here', async () => {
  const { s, book, id, page, removed } = await ready();
  await book.attach(page, id, { name: 'a.jpg', ...PICTURE });
  s.survey.marks = [];
  await book.sendMedia(s.link); // not known here yet
  await book.sendMedia(s.link);
  assert.deepEqual([book.media.strays(page, []), removed, s.asked], [[id], [], ['+a.jpg']]);
  assert.equal(book.mediaToSend, 0); // nobody has to wait for it
  await book.media.remove(page, id, 'a.jpg');
  await book.sendMedia(s.link);
  assert.deepEqual([removed, book.media.waiting(), s.asked.length], [['a.jpg'], 0, 1]);
});

test('a removal waits for its stick, and for the survey that is no longer on the phone', async () => {
  const { s, book, id, page, removed } = await ready();
  await book.attach(page, id, { name: 'a.jpg', ...PICTURE });
  await book.sendMedia(s.link);
  await book.media.remove(page, id, 'a.jpg');
  s.fail = new Refused(404, 'No such mark'); // another stick, and nobody has noticed yet
  s.here = false;
  await book.sendMedia(s.link);
  assert.deepEqual([book.media.waiting(), s.asked.length], [1, 2]);
  await book.sendMedia(s.link);
  assert.equal(s.asked.length, 2); // not asked again
  await book.forget(page);
  s.fail = null;
  s.here = true;
  await book.refresh(s.link);
  await book.sendMedia(s.link);
  assert.deepEqual([s.survey.marks[0].media, book.media.waiting(), removed], [[], 0, ['a.jpg']]);
});

test('removed while it is being refused stays removed', async () => {
  const { s, book, id, page, storage } = await ready();
  await book.attach(page, id, { name: 'a.jpg', ...PICTURE });
  s.before = async () => { await book.media.remove(page, id, 'a.jpg'); throw new Refused(400, 'Too large'); };
  await book.sendMedia(s.link);
  assert.equal(JSON.parse((await storage.getItem('media:a.jpg'))!).state, 'gone');
});

test('the scanner answers before the phone has read its own notes', async () => {
  const s = scanner();
  const first = open();
  const { id, mark } = newMark('Junction', 5);
  await first.book.mark(null, first.book.running('s'), id, mark);
  await first.book.attach(first.book.running('s'), id, { name: 'a.jpg', ...PICTURE });
  const again = open(first.storage);
  await again.book.refresh(s.link);
  await again.book.load();
  await again.book.send(s.link);
  await again.book.sendMedia(s.link);
  assert.deepEqual([s.asked, again.book.media.waiting()], [['+a.jpg'], 0]);
});

test('nothing goes to another stick, and a full phone says so', async () => {
  const { s, book, id, page, storage, removed } = await ready();
  await book.attach(page, id, { name: 'a.jpg', ...PICTURE });
  s.here = false;
  await book.refresh(s.link);
  await book.sendMedia(s.link);
  assert.deepEqual([s.asked, book.mediaToSend, book.pages()[0].media], [[], 0, 1]);
  storage.setItem = async () => { // while the scanner would take it
    s.here = true;
    await book.refresh(s.link);
    await book.sendMedia(s.link);
    throw new Error('full');
  };
  await assert.rejects(book.attach(page, id, { name: 'b.jpg', ...PICTURE }), /full/);
  assert.ok(!s.asked.includes('+b.jpg'));
  assert.deepEqual([removed, book.media.of(page, id).length], [['b.jpg'], 1]);
  await book.forget(page);
  assert.deepEqual([removed, book.media.waiting()], [['b.jpg', 'a.jpg'], 0]);
});

test('the demo takes them too, and they are counted in words', async () => {
  const demo = new DemoScanner();
  await demo.command('start', {});
  const { id } = (await demo.surveys()).surveys.find((x) => x.active)!;
  const { id: mark, mark: made } = newMark('Junction', 1);
  await demo.mark(id, mark, made);
  await demo.attach(id, mark, 'demo-a.jpg');
  await demo.mark(id, mark, { ...made, text: 'left' });
  assert.deepEqual((await demo.surveys()).surveys.find((x) => x.id === id)!.marks[0].media?.map((m) => m.name), ['demo-a.jpg']);
  await demo.detach(id, mark, 'demo-a.jpg');
  assert.deepEqual((await demo.surveys()).surveys.find((x) => x.id === id)!.marks[0].media, []);
  demo.stop();
  assert.equal(countText([{ type: 'picture' }, { type: 'voice' }, { type: 'picture' }]), '2 pictures, 1 voice note');
  assert.equal(countText([{ type: 'picture' }]), '1 picture');
});
