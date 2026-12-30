// What the phone knows about surveys: a copy that can be read without the scanner, and marks that still have to be sent.
import { Attached, type Item, MEDIA } from './attached.ts';
import { Refused } from './calls.ts';
import type { ScannerLink } from './link.ts';
import type { Details, Mark, NewMark, Survey } from './view.ts';

export interface Storage {
  getItem(key: string): Promise<string | null>;
  setItem(key: string, value: string): Promise<void>;
  removeItem(key: string): Promise<void>;
  getAllKeys(): Promise<readonly string[]>;
}

/** For the demo: forgotten when the app ends. */
export function memory(): Storage {
  const m = new Map<string, string>();
  return {
    getItem: async (k) => m.get(k) ?? null, setItem: async (k, v) => void m.set(k, v),
    removeItem: async (k) => void m.delete(k), getAllKeys: async () => [...m.keys()],
  };
}

/** page: key of the survey. mark null: to be removed. refused: the scanner's reason, it is not sent again */
type Waiting = { page: string; id: string; mark: NewMark | null; refused?: string };
/** A new name that the scanner does not have yet. over: names it may replace there: the one it was changed from, and earlier ones given here, which may have arrived without an answer */
type Renaming = { page: string; name: string; over: (string | null)[]; refused?: string };
type Saved = { survey: Survey; scanner: string; seenAt: number };
/** The name in the survey is the one given on this phone. old: the one on the scanner. asks: somebody else changed that one meanwhile, so the user has to choose. unsafe: lost if the app ends now */
export type NewName = { old: string | null; asks: boolean; refused: string | null; unsafe: boolean };
export type Page = Saved & { key: string; here: boolean; waiting: number; refused: string | null; renamed: NewName | null; media: number }; // media: pictures and voice notes that are only on this phone

const PAGE = 'survey:', PICTURE = 'picture:', MARK = 'mark:', NAME = 'name:';
// Surveys found on the disk are named after their folder, and another stick may have the same folder.
const key = (s: Survey) => `${s.id}|${s.started_at ?? ''}`;
const unknown = (id: string) => `${id}|?`; // a recording that is running, but has not been read yet
const fromFolder = (k: string) => /_\d+-\d+\|/.test(k);
const place = (w: Waiting) => `${MARK}${w.page}|${w.id}`;

/** What a scanner with older software leaves out. */
const whole = (s: Survey): Survey => ({ ...s, project: s.project ?? null, team: s.team ?? null, note: s.note ?? null, marks: s.marks ?? [], problems: s.problems ?? [],
  notes_files: s.notes_files ?? [], segments: s.segments ?? [], watched: s.watched ?? 'none' });

const LATE_MS = 3_600_000;

export class Book {
  available = true;
  /** Marks set in this app whose place is not known yet. Those of another phone have its clock and perhaps another map. */
  private placeless = new Set<string>();
  writable = true;
  error: string | null = null;
  private saved = new Map<string, Saved>();
  private here: string[] = []; // keys of what is on the scanner, in its order
  private waiting: Waiting[] = [];
  private names = new Map<string, Renaming>(); // by page
  private failed = new Set<string>(); // what the phone's storage did not take
  private loading = Promise.resolve();
  private written = new Map<string, number>(); // by page: when the scanner last answered to a change of it
  private clock = 0; // counts requests and answers
  private sending = false;
  private closed = false;
  private storage: Storage;
  private scanner: string;
  private changed: () => void;
  readonly media: Attached;

  constructor(storage: Storage, scanner: string, changed: () => void, removeFile: (name: string) => Promise<void> = async () => {}) {
    this.storage = storage;
    this.scanner = scanner;
    this.changed = () => { if (!this.closed) changed(); };
    this.media = new Attached(storage, removeFile, this.changed);
  }

  /** Another scanner is chosen: nothing more may be sent from here. */
  close() {
    this.closed = true;
  }

  load() {
    return this.loading = this.readAll();
  }

  private async readAll() {
    try {
      const all = await this.storage.getAllKeys();
      const read = async (prefix: string, use: (value: any) => void) => {
        for (const k of all) {
          if (!k.startsWith(prefix)) continue;
          try {
            use(JSON.parse((await this.storage.getItem(k)) ?? 'null'));
          } catch {
            // one damaged entry must not hide the others
          }
        }
      };
      await read(MARK, (w: Waiting | null) => { if (w?.id && w.page && !this.waiting.some((x) => place(x) === place(w))) this.waiting.push(w); });
      for (const w of this.waiting) if (w.mark && !w.mark.place) this.placeless.add(w.id);
      await read(NAME, (r: Renaming | null) => {
        if (r?.page && r.name && Array.isArray(r.over)) this.names.set(r.page, r);
      });
      await read(MEDIA, (i) => this.media.loaded(i));
      for (const k of this.here) this.known(k); // the scanner may have answered faster than the phone's storage
      this.changed();
      await read(PAGE, (p: Saved | null) => { if (p?.survey?.id && !this.saved.has(key(p.survey))) this.saved.set(key(p.survey), { ...p, survey: whole(p.survey) }); });
    } catch {
      this.failed.add('');
    }
    this.changed();
  }

  private async keep(k: string, value: string) {
    try {
      await this.storage.setItem(k, value);
      this.failed.delete(k);
    } catch {
      this.failed.add(k); // said on the screen
    }
    this.changed();
  }

  /** Without making room: a name is soon typed again, a picture of the map is not. What is not safe is said. */
  private keepName = (r: Renaming) => this.keep(NAME + r.page, JSON.stringify(r));

  /** Marks are worth more than pictures: makes room for them, oldest survey first. */
  private async keepMark(w: Waiting) {
    const at = place(w), value = JSON.stringify(w);
    await this.keep(at, value);
    if (!this.failed.has(at)) return;
    const age = (k: string) => this.saved.get(k.slice(PICTURE.length))?.survey.started_at ?? '';
    const pictures = (await this.storage.getAllKeys().catch(() => [])).filter((k) => k.startsWith(PICTURE)).sort((a, b) => age(a).localeCompare(age(b)));
    for (const k of pictures) {
      const room = (await this.storage.getItem(k).catch(() => null))?.length ?? 0;
      await this.drop(k);
      if (!this.waiting.includes(w)) return;
      await this.keep(at, value);
      if (!this.failed.has(at) || room > value.length) return; // when so much room does not help, the other pictures would be lost for nothing
    }
  }

  private async drop(k: string) {
    this.failed.delete(k);
    await this.storage.removeItem(k).catch(() => {});
  }

  /** The phone could not keep a copy of everything. */
  get full() { return this.failed.size > 0; }

  /** Marks that are lost if the app ends now. */
  get unsafe() { return this.waiting.filter((w) => this.failed.has(place(w))).length; }

  get unsent() { return this.waiting.filter((w) => !w.refused).length; }

  /** Names that can be sent as soon as their recording is there. */
  get unsentNames() { return [...this.names.values()].filter((r) => !r.refused && !this.asks(r)).length; }

  /** The scanner has a name that this one was not meant to replace. */
  private asks(r: Renaming) {
    const old = this.saved.get(r.page)?.survey.name;
    return old !== undefined && old !== r.name && !r.over.includes(old);
  }

  private put(given: Survey) {
    const survey = whole(given);
    const k = key(survey);
    const before = this.saved.get(k);
    const page = { survey, scanner: this.scanner, seenAt: Date.now() };
    this.saved.set(k, page);
    if (JSON.stringify(before?.survey) !== JSON.stringify(survey)) void this.keep(PAGE + k, JSON.stringify(page));
    this.known(k);
    return k;
  }

  /** What the scanner answers to a change is newer than any list that was asked for before. */
  private answered(given: Survey) {
    this.written.set(this.put(given), ++this.clock);
  }

  /** What was made before the recording was read belongs to this one. */
  private known(k: string) {
    const from = unknown(this.saved.get(k)!.survey.id);
    this.media.moved(from, k);
    for (const w of this.waiting.filter((x) => x.page === from)) {
      const next = { ...w, page: k };
      this.waiting = this.waiting.map((x) => (x === w ? next : x));
      void this.keepMark(next).then(() => this.drop(place(w)));
    }
  }

  /** Key of the recording that is running. */
  running(id: string) {
    return this.here.find((k) => this.saved.get(k)?.survey.id === id) ?? [...this.saved].findLast(([k, p]) => p.survey.id === id && p.survey.active && !fromFolder(k))?.[0] ?? unknown(id);
  }

  /** Newest first. here: on the connected scanner */
  pages(): Page[] {
    const all = [...this.saved].map(([k, p]) => {
      const mine = this.waiting.filter((w) => w.page === k);
      const r = this.names.get(k);
      const old = p.survey.name;
      return { ...p, key: k, here: this.here.includes(k), waiting: mine.length, refused: mine.find((w) => w.refused)?.refused ?? null, media: this.media.onlyHere(k),
        renamed: r && r.name !== old ? { old, asks: this.asks(r), refused: r.refused ?? null, unsafe: this.failed.has(NAME + k) } : null,
        survey: mine.length || r ? { ...p.survey, name: r?.name ?? old, marks: withWaiting(p.survey.marks, mine) } : p.survey };
    });
    return all.sort((a, b) => Number(!!b.survey.active && b.here) - Number(!!a.survey.active && a.here) || (b.survey.started_at ?? '').localeCompare(a.survey.started_at ?? ''));
  }

  /** Given on this phone, and not on the scanner yet. */
  newName = (page: string) => this.names.get(page)?.name ?? null;

  marks(page: string): Mark[] {
    return withWaiting(this.saved.get(page)?.survey.marks ?? [], this.waiting.filter((w) => w.page === page));
  }

  private async read(link: ScannerLink) {
    const asked = ++this.clock;
    const list = await link.surveys();
    this.available = list.available;
    this.writable = list.writable;
    this.here = list.surveys.map((s) => (this.saved.has(key(s)) && (this.written.get(key(s)) ?? 0) > asked ? key(s) : this.put(s)));
  }

  /** Reads the list and sends what is waiting. */
  async refresh(link: ScannerLink) {
    if (this.closed) return;
    try {
      await this.read(link);
      this.error = null;
    } catch (e) {
      this.error = e instanceof Error ? e.message : String(e);
    }
    this.changed();
    await this.send(link);
  }

  async describe(link: ScannerLink, page: string, details: Details) {
    if (fromFolder(page)) await this.read(link); // is it still the same stick?
    if (this.closed || !this.here.includes(page)) throw new Error('This recording is not in the scanner now.');
    const renaming = this.names.get(page);
    const same = !!renaming && details.name?.trim() === renaming.name; // only shown in the form: it goes its own way, which asks before it replaces the name of somebody else
    const { name: _, ...others } = details;
    const given: Details = same ? others : details;
    if (Object.keys(given).length) {
      const answer = whole(await link.describe(this.saved.get(page)!.survey.id, given));
      this.answered(answer);
      if (renaming && given.name !== undefined && (given.name.trim() || null) === answer.name && this.names.get(page) === renaming) await this.dropName(page);
      this.changed();
      const lost = (['name', 'project', 'team', 'note'] as const).filter((k) => given[k]?.trim() && !answer[k]);
      if (lost.length) throw new Error(`The software of this scanner is too old to keep: ${lost.join(', ')}`);
    }
    if (same) await this.send(link);
  }

  private async dropName(page: string) {
    this.names.delete(page);
    await this.drop(NAME + page);
  }

  /** At any time: kept on the phone first, and on the scanner as soon as it has this recording. Its folders and files keep their names. */
  async rename(link: ScannerLink | null, page: string, given: string) {
    await this.loading; // an earlier name that waits is read, not written over
    const name = given.replace(/[\uD800-\uDBFF]$/, '').trim(); // the scanner cannot keep half a character, such as a cut emoji
    const survey = this.saved.get(page)?.survey;
    if (!name) throw new Error('Please enter a name.');
    if (!survey) throw new Error('This survey is no longer on the phone.');
    const before = this.names.get(page);
    if (!before && name === survey.name) return;
    const r: Renaming = { page, name, over: before ? [...new Set([...before.over, before.name])] : [survey.name] };
    this.names.set(page, r);
    this.changed();
    await this.keepName(r);
    if (link) await this.send(link);
  }

  /** The answer when somebody else changed the name on the scanner meanwhile. seen: the name there that the user was asked about */
  async chooseName(link: ScannerLink | null, page: string, mine: boolean, seen: string | null) {
    const before = this.names.get(page);
    if (!before) return;
    if (mine) {
      const r: Renaming = { page, name: before.name, over: [...before.over, seen] };
      this.names.set(page, r);
      this.changed();
      await this.keepName(r);
      if (link) await this.send(link);
    } else {
      await this.dropName(page);
      this.changed();
    }
  }

  /** Kept on the phone first, so a mark is never lost with the link. The same id again changes it; null removes it. */
  async mark(link: ScannerLink | null, page: string, id: string, given: NewMark | null) {
    const mark = given && { ...given, place: given.place ?? this.marks(page).find((m) => m.id === id)?.place ?? null }; // it may have been found meanwhile
    if (mark && !mark.place) this.placeless.add(id);
    else this.placeless.delete(id);
    const w: Waiting = { page, id, mark };
    this.waiting = [...this.waiting.filter((x) => place(x) !== place(w)), w];
    this.changed();
    await this.keepMark(w);
    if (!mark) await this.media.forget(page, id);
    if (link) await this.send(link);
  }

  /** The file is there already. While it was made, the recording may have been read and the mark moved to its page, or the mark was removed. */
  async attach(page: string, mark: string, file: Pick<Item, 'name' | 'type' | 'bytes' | 'seconds'>) {
    const now = [page, ...this.saved.keys()].find((k) => this.marks(k).some((m) => m.id === mark));
    if (!now) return this.media.dropFile(file.name);
    await this.media.add({ ...file, page: now, mark });
  }

  /** Those for a survey on the connected scanner. */
  get mediaToSend() {
    const refused = this.waiting.filter((w) => w.refused).map((w) => w.id);
    return this.here.reduce((n, k) => n + this.media.waiting(k, this.marks(k).map((m) => m.id).filter((id) => !refused.includes(id))), 0);
  }

  /** Pictures and voice notes, each after its mark. Only while the scanner is not recording: that comes first. */
  async sendMedia(link: ScannerLink) {
    if (this.closed || !this.media.waiting()) return;
    if (this.media.pages().some(fromFolder)) await this.read(link).catch(() => { this.here = []; });
    const ready = (page: string, mark: string) => {
      if (this.closed || !this.here.includes(page) || this.waiting.some((w) => w.page === page && w.id === mark)) return null;
      const { survey } = this.saved.get(page)!;
      return survey.marks.some((m) => m.id === mark) ? survey.id : '';
    };
    await this.media.send(link, ready, (s) => { if (!this.closed) this.answered(s); }, () => this.read(link));
  }

  private namesReady = () => [...this.names.values()].filter((r) => !r.refused && this.here.includes(r.page) && !this.asks(r));

  private async sendNames(link: ScannerLink) {
    if (!this.namesReady().length) return;
    try {
      await this.read(link); // the name there may have changed, or the stick
    } catch {
      return;
    }
    const tried = new Set<Renaming>();
    for (let r; !this.closed && (r = this.namesReady().find((x) => !tried.has(x)));) { // looked for anew each time: it may be changed while it is sent
      tried.add(r);
      const { survey } = this.saved.get(r.page)!;
      try {
        // Also when the scanner shows this name already: it may have it only in its memory, because the stick could not be written.
        const answer = await link.describe(survey.id, { name: r.name }, survey.name);
        if (this.saved.has(r.page)) this.answered(answer);
        if (answer.name === r.name && this.names.get(r.page) === r) await this.dropName(r.page);
      } catch (e) {
        if (!(e instanceof Refused)) return; // no link: later
        if (e.code === 409) await this.read(link).catch(() => {}); // another phone was faster: with its name there, the user is asked
        if (e.code !== 400 || this.names.get(r.page) !== r) continue;
        const refused = { ...r, refused: e.message };
        this.names.set(r.page, refused);
        await this.keepName(refused);
      }
    }
  }

  /** Only to surveys that are in the scanner now; the others wait for their stick. */
  async send(link: ScannerLink) {
    const ready = () => this.waiting.filter((w) => !w.refused && this.here.includes(w.page));
    if (this.sending || this.closed || !(ready().length || this.namesReady().length)) return;
    this.sending = true;
    try {
      if (ready().some((w) => fromFolder(w.page))) await this.read(link).catch(() => { this.here = []; });
      for (const w of ready()) {
        if (this.closed) return;
        if (!this.waiting.includes(w)) continue; // changed meanwhile, the newer one follows
        const survey = this.saved.get(w.page)!.survey.id;
        try {
          this.answered(w.mark ? await link.mark(survey, w.id, w.mark) : await link.unmark(survey, w.id));
          if (!this.waiting.includes(w)) continue;
          this.waiting = this.waiting.filter((x) => x !== w);
          await this.drop(place(w));
        } catch (e) {
          // Without a link it stays and is tried again. What the scanner will never take must not be sent for ever.
          if (e instanceof Refused && e.code === 400) {
            const refused = { ...w, refused: e.message };
            this.waiting = this.waiting.map((x) => (x === w ? refused : x));
            await this.keepMark(refused);
          }
        }
      }
      await this.sendNames(link);
    } finally {
      this.sending = false;
    }
    this.changed();
  }

  /** Where a mark was set is known only later when the phone is behind with its calculation, or had no link. */
  async findPlaces(link: ScannerLink | null, page: string, placeAt: (ms: number) => number[] | null, now = Date.now()) {
    for (const id of [...this.placeless]) {
      const m = this.marks(page).find((x) => x.id === id); // as it is now: it may have changed while the last one was sent
      if (!m) continue;
      const set = Date.parse(m.phone_time ?? '');
      if (!(now - set < LATE_MS)) this.placeless.delete(id);
      const found = this.placeless.has(id) ? placeAt(set) : null;
      if (found) await this.mark(link, page, id, { kind: m.kind, text: m.text, at_s: m.at_s, phone_time: m.phone_time, place: found });
    }
  }

  picture = (k: string) => this.storage.getItem(PICTURE + k).catch(() => null);

  /** One per survey: the newest. */
  async addPicture(page: string, data: string): Promise<boolean> {
    if (!this.saved.has(page)) return false;
    const k = PICTURE + page;
    await this.keep(k, data);
    return !this.failed.delete(k); // not kept: that is said at once and needs no further mention
  }

  /** Only the copy on the phone. */
  async forget(k: string) {
    const marks = this.waiting.filter((w) => w.page === k);
    this.saved.delete(k);
    this.here = this.here.filter((h) => h !== k);
    this.waiting = this.waiting.filter((w) => w.page !== k);
    this.names.delete(k);
    await Promise.all([PAGE + k, PICTURE + k, NAME + k, ...marks.map(place)].map((x) => this.drop(x)));
    await this.media.forget(k);
    this.changed();
  }
}

function withWaiting(marks: Mark[], waiting: Waiting[]): Mark[] {
  const changed = new Map(waiting.map((w) => [w.id, w.mark]));
  const out = marks.filter((m) => !changed.has(m.id));
  for (const [id, m] of changed) {
    if (m) out.push({ id, kind: m.kind, text: m.text ?? null, at_s: m.at_s ?? null, phone_time: m.phone_time ?? null, place: m.place ?? null, folder: null, file: null, media: marks.find((x) => x.id === id)?.media });
  }
  return out.sort((a, b) => (a.at_s ?? 0) - (b.at_s ?? 0));
}

let count = 0;
export function newMark(kind: string, at_s: number | null, where: number[] | null = null): { id: string; mark: NewMark } {
  const now = new Date();
  const id = `${now.getTime().toString(36)}-${(count++).toString(36)}-${Math.floor(Math.random() * 1e6).toString(36)}`;
  return { id, mark: { kind, text: null, at_s: at_s === null ? null : Math.round(at_s * 10) / 10, place: where, phone_time: now.toISOString() } };
}
