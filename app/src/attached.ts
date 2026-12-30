// Pictures and voice notes of the marks. They stay on this phone; a copy goes to the scanner when it is not recording.
import { Refused } from './calls.ts';
import type { Storage } from './book.ts';
import type { ScannerLink } from './link.ts';
import type { Media, Survey } from './view.ts';

/** page, mark: where it belongs, see book.ts. new: not on the scanner yet. gone: to be removed there. refused: the scanner's reason, it is not sent again */
export type Item = { page: string; mark: string; name: string; type: Media['type']; bytes: number; seconds?: number; state: 'new' | 'sent' | 'gone'; refused?: string };

export const MEDIA = 'media:';
const key = (i: Item) => MEDIA + i.name; // a name is used only once

export class Attached {
  /** Longest side of a picture in pixels, from the settings. */
  side = 2560;
  /** Does the connected scanner take them? null: not known */
  taken: boolean | null = null;
  /** Are they being sent now, if there are any? Not while the scanner does something else. */
  quiet = false;
  /** Why the scanner does not take them now. */
  trouble: string | null = null;
  /** Begins the names of files that are not worth keeping. */
  prefix = '';
  private items: Item[] = [];
  private sending = false;
  private storing = new Set<string>(); // names; not sent yet, because the phone may have no room
  private storage: Storage;
  private removeFile: (name: string) => Promise<void>;
  private changed: () => void;

  constructor(storage: Storage, removeFile: (name: string) => Promise<void>, changed: () => void) {
    this.storage = storage;
    this.removeFile = removeFile;
    this.changed = changed;
  }

  private open = (i: Item) => i.state !== 'sent' && !i.refused && !this.storing.has(i.name);

  /** For a file that belongs to a mark; never the same twice. */
  newName = (mark: string, ending: 'jpg' | 'm4a') => `${this.prefix}${mark}-${Date.now().toString(36)}.${ending}`;

  loaded(i: Item | null) {
    if (i?.name && i.page && i.mark && !this.items.some((x) => x.name === i.name)) this.items.push(i);
  }

  dropFile = (name: string) => this.removeFile(name).catch(() => {});

  private replace(old: Item, next: Item | null) {
    this.items = this.items.flatMap((x) => (x !== old ? [x] : next ? [next] : []));
    this.changed();
    return next ? this.storage.setItem(key(next), JSON.stringify(next)) : this.storage.removeItem(key(old)).catch(() => {});
  }

  /** The file is there already. Fails when the phone cannot remember it: then nothing is kept. */
  async add(given: Omit<Item, 'state'>) {
    const item: Item = { ...given, state: 'new' };
    this.storing.add(item.name);
    this.items.push(item); // first, because it may be moved to another page while it is stored
    this.changed();
    try {
      await this.storage.setItem(key(item), JSON.stringify(item));
    } catch (e) {
      this.items = this.items.filter((x) => x.name !== item.name);
      this.changed();
      await this.dropFile(item.name);
      throw e;
    } finally {
      this.storing.delete(item.name);
      this.changed();
    }
  }

  of = (page: string, mark: string) => this.items.filter((i) => i.page === page && i.mark === mark && i.state !== 'gone');
  /** Those whose mark was removed by somebody else. */
  strays = (page: string, marks: string[]) => [...new Set(this.items.filter((i) => i.page === page && i.state === 'new' && !marks.includes(i.mark)).map((i) => i.mark))];
  isGone = (name: string) => this.items.some((i) => i.name === name && i.state === 'gone');
  /** @param marks only those of these */
  waiting = (page?: string, marks?: string[]) => this.items.filter((i) => this.open(i) && (page === undefined || i.page === page) && (!marks || marks.includes(i.mark))).length;
  /** Those that exist only here. */
  onlyHere = (page: string) => this.items.filter((i) => i.page === page && i.state === 'new').length;
  pages = () => [...new Set(this.items.filter(this.open).map((i) => i.page))];

  /** Also when it was perhaps sent already and only the answer was lost. */
  async remove(page: string, mark: string, name: string) {
    const old = this.items.find((i) => i.name === name);
    const gone: Item = { ...(old ?? { page, mark, name, type: name.endsWith('.jpg') ? 'picture' : 'voice', bytes: 0 }), state: 'gone', refused: undefined };
    if (!old) this.items.push(gone);
    await Promise.resolve(this.replace(old ?? gone, gone)).catch(() => {});
    await this.dropFile(name);
  }

  /** The recording has been read, and now it is known which one it is. */
  moved(from: string, to: string) {
    for (const i of this.items.filter((x) => x.page === from)) Promise.resolve(this.replace(i, { ...i, page: to })).catch(() => {});
  }

  /** The mark is removed, and the scanner removes its files with it; or the survey is removed from the phone, then the scanner still has to hear what else was removed. */
  async forget(page: string, mark?: string) {
    for (const i of this.items.filter((x) => x.page === page && (mark === undefined ? x.state !== 'gone' : x.mark === mark))) {
      await this.replace(i, null);
      await this.dropFile(i.name);
    }
  }

  /** @param ready id of the survey if this mark is on the connected scanner, '' if the survey is there without the mark. put: takes what the scanner answers. read: asks it for its list */
  async send(link: ScannerLink, ready: (page: string, mark: string) => string | null, put: (s: Survey) => void, read: () => Promise<void>) {
    if (this.sending) return;
    this.sending = true;
    try {
      for (const item of this.items.filter(this.open)) {
        if (!this.items.includes(item)) continue; // removed meanwhile
        const survey = ready(item.page, item.mark);
        if (survey === '' && item.state === 'gone') await this.replace(item, null); // it went with the mark
        if (!survey) continue;
        try {
          put(await (item.state === 'gone' ? link.detach(survey, item.mark, item.name) : link.attach(survey, item.mark, item.name)));
          this.trouble = null;
          if (this.items.includes(item)) await this.replace(item, item.state === 'gone' ? null : { ...item, state: 'sent' });
        } catch (e) {
          if (!(e instanceof Refused)) return; // no link: tried again later
          if (e.code === 400) {
            if (this.items.includes(item)) await this.replace(item, { ...item, refused: e.message });
          } else if (e.code === 404) { // the mark was removed by another phone, or this is another stick
            await read();
            if (ready(item.page, item.mark)) return;
            if (item.state === 'gone' && ready(item.page, item.mark) === '') await this.replace(item, null);
          } else {
            this.trouble = e.message;
            return; // it would say the same about the others
          }
        }
      }
    } catch {
      // the phone's storage is full: it is sent again, which does no harm
    } finally {
      this.sending = false;
      this.changed();
    }
  }
}

/** "2 pictures, 1 voice note" */
export function countText(list: { type: Media['type'] }[]): string {
  const say = (n: number, one: string) => (n ? [`${n} ${one}${n === 1 ? '' : 's'}`] : []);
  const pictures = list.filter((x) => x.type === 'picture').length;
  return [...say(pictures, 'picture'), ...say(list.length - pictures, 'voice note')].join(', ');
}
