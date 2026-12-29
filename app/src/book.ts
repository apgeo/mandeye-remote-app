// What the phone knows about surveys: a copy that can be read without the scanner, and marks that still have to be sent.
import type { ScannerLink } from './link.ts';
import type { Mark, NewMark, Survey } from './view.ts';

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

type Waiting = { survey: string; id: string; mark: NewMark | null }; // null: to be removed
export type Page = { key: string; survey: Survey; scanner: string; seenAt: number; here: boolean; waiting: number };

const PAGE = 'survey:', PICTURE = 'picture:', WAITING = 'marks-to-send';
// Surveys found on the disk are named after their folder, and another stick may have the same folder.
const key = (s: Survey) => `${s.id}|${s.started_at ?? ''}`;

export class Book {
  available = true;
  writable = true;
  error: string | null = null;
  /** Not everything could be kept on the phone. */
  full = false;
  private saved = new Map<string, { survey: Survey; scanner: string; seenAt: number }>();
  private here: string[] = []; // keys of what is on the scanner, in its order
  private waiting: Waiting[] = [];
  private sending = false;
  private storage: Storage;
  private scanner: string;
  private changed: () => void;

  constructor(storage: Storage, scanner: string, changed: () => void) {
    this.storage = storage;
    this.scanner = scanner;
    this.changed = changed;
  }

  async load() {
    try {
      for (const k of await this.storage.getAllKeys()) {
        if (!k.startsWith(PAGE)) continue;
        try {
          const page = JSON.parse((await this.storage.getItem(k))!);
          if (page?.survey?.id && !this.saved.has(key(page.survey))) this.saved.set(key(page.survey), page);
        } catch {
          // one damaged page must not hide the others
        }
      }
      const waiting = JSON.parse((await this.storage.getItem(WAITING)) ?? '[]');
      if (Array.isArray(waiting)) this.waiting = [...waiting, ...this.waiting];
    } catch {
      this.full = true;
    }
    this.changed();
  }

  private async keep(k: string, value: string) {
    try {
      await this.storage.setItem(k, value);
      this.full = false;
    } catch {
      this.full = true; // said on the screen; the scanner has everything that was sent
    }
  }

  private put(survey: Survey) {
    const k = key(survey);
    const before = this.saved.get(k);
    const page = { survey, scanner: this.scanner, seenAt: Date.now() };
    this.saved.set(k, page);
    if (JSON.stringify(before?.survey) !== JSON.stringify(survey)) void this.keep(PAGE + k, JSON.stringify(page));
    return k;
  }

  /** Newest first. here: on the connected scanner */
  pages(): Page[] {
    const all = [...this.saved].map(([k, p]) => {
      const mine = this.waiting.filter((w) => w.survey === p.survey.id);
      return { ...p, key: k, here: this.here.includes(k), waiting: mine.length, survey: mine.length ? { ...p.survey, marks: withWaiting(p.survey.marks, mine) } : p.survey };
    });
    return all.sort((a, b) => Number(!!b.survey.active && b.here) - Number(!!a.survey.active && a.here) || (b.survey.started_at ?? '').localeCompare(a.survey.started_at ?? ''));
  }

  /** The marks of a recording that is running, even if the list was never read from the scanner. */
  marks(survey: string): Mark[] {
    const page = [...this.saved.values()].findLast((p) => p.survey.id === survey);
    return withWaiting(page?.survey.marks ?? [], this.waiting.filter((w) => w.survey === survey));
  }

  /** Reads the list and sends what is waiting. */
  async refresh(link: ScannerLink) {
    try {
      const list = await link.surveys();
      this.available = list.available;
      this.writable = list.writable;
      this.here = list.surveys.map((s) => this.put(s));
      this.error = null;
    } catch (e) {
      this.error = e instanceof Error ? e.message : String(e);
    }
    this.changed();
    await this.send(link);
  }

  async describe(link: ScannerLink, id: string, details: Parameters<ScannerLink['describe']>[1]) {
    this.put(await link.describe(id, details));
    this.changed();
  }

  /** Kept on the phone first, so a mark is never lost with the link. The same id again changes it; null removes it. */
  async mark(link: ScannerLink | null, survey: string, id: string, mark: NewMark | null) {
    this.waiting = [...this.waiting.filter((w) => w.survey !== survey || w.id !== id), { survey, id, mark }];
    this.changed();
    await this.keep(WAITING, JSON.stringify(this.waiting));
    if (link) await this.send(link);
  }

  get unsent() { return this.waiting.length; }

  async send(link: ScannerLink) {
    if (this.sending || !this.waiting.length) return;
    this.sending = true;
    try {
      for (const w of [...this.waiting]) {
        if (!this.waiting.includes(w)) continue; // changed meanwhile, the newer one follows
        try {
          this.put(w.mark ? await link.mark(w.survey, w.id, w.mark) : await link.unmark(w.survey, w.id));
          this.waiting = this.waiting.filter((x) => x !== w);
        } catch {
          // No link, or the stick with this survey is not in the scanner: stays, and is tried again later.
        }
      }
      await this.keep(WAITING, JSON.stringify(this.waiting));
    } finally {
      this.sending = false;
    }
    this.changed();
  }

  picture = (k: string) => this.storage.getItem(PICTURE + k).catch(() => null);

  /** One per survey: the newest. @param survey its id */
  async addPicture(survey: string, data: string): Promise<boolean> {
    const found = [...this.saved].findLast(([, p]) => p.survey.id === survey);
    if (!found) return false;
    await this.keep(PICTURE + found[0], data);
    this.changed();
    return !this.full;
  }

  /** Only the copy on the phone. */
  async forget(k: string) {
    this.saved.delete(k);
    this.here = this.here.filter((h) => h !== k);
    this.changed();
    await Promise.all([this.storage.removeItem(PAGE + k), this.storage.removeItem(PICTURE + k)]).catch(() => {});
  }
}

function withWaiting(marks: Mark[], waiting: Waiting[]): Mark[] {
  const changed = new Map(waiting.map((w) => [w.id, w.mark]));
  const out = marks.filter((m) => !changed.has(m.id));
  for (const [id, m] of changed) {
    if (m) out.push({ id, kind: m.kind, text: m.text ?? null, at_s: m.at_s ?? null, phone_time: m.phone_time ?? null, place: m.place ?? null, folder: null, file: null });
  }
  return out.sort((a, b) => (a.at_s ?? 0) - (b.at_s ?? 0));
}

let count = 0;
export function newMark(kind: string, at_s: number | null, place: number[] | null = null): { id: string; mark: NewMark } {
  const now = new Date();
  const id = `${now.getTime().toString(36)}-${(count++).toString(36)}-${Math.floor(Math.random() * 1e6).toString(36)}`;
  return { id, mark: { kind, text: null, at_s: at_s === null ? null : Math.round(at_s * 10) / 10, place, phone_time: now.toISOString() } };
}
