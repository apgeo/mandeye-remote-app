import type { MediaFiles } from './mediaTypes.ts';

/** In the browser's database, because its other storage holds only a few MB. */
function ask<T>(mode: IDBTransactionMode, use: (files: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((done, failed) => {
    const opening = indexedDB.open('mandeye-media', 1);
    opening.onupgradeneeded = () => opening.result.createObjectStore('files');
    opening.onerror = () => failed(opening.error);
    opening.onsuccess = () => {
      const work = opening.result.transaction('files', mode);
      const request = use(work.objectStore('files'));
      work.oncomplete = () => { opening.result.close(); done(request.result); };
      work.onabort = work.onerror = () => { opening.result.close(); failed(work.error); };
    };
  });
}

export const fileOf = (name: string) => ask<Blob | undefined>('readonly', (f) => f.get(name));

async function smaller(from: Blob, side: number): Promise<Blob> {
  const picture = await createImageBitmap(from);
  const scale = Math.min(1, side / Math.max(picture.width, picture.height));
  const canvas = document.createElement('canvas');
  canvas.width = Math.round(picture.width * scale);
  canvas.height = Math.round(picture.height * scale);
  canvas.getContext('2d')!.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return new Promise((done, failed) => canvas.toBlob((b) => (b ? done(b) : failed(new Error('This picture cannot be read.'))), 'image/jpeg', 0.85));
}

const never = async () => { throw new Error('Voice notes need the app.'); };

/** A browser allows the microphone only to pages with https, and the scanner has none. */
export const mediaFiles: MediaFiles = {
  voice: false,
  async keepPicture(name, from, side) {
    const picture = await smaller(from as Blob, side);
    await ask('readwrite', (f) => f.put(picture, name));
    return picture.size;
  },
  async uri(name) {
    const file = await fileOf(name).catch(() => undefined);
    if (!file) return null;
    return new Promise((done) => { // the page may show data:, but not blob:
      const reader = new FileReader();
      reader.onload = () => done(reader.result as string);
      reader.onerror = () => done(null);
      reader.readAsDataURL(file);
    });
  },
  remove: async (name) => { await ask('readwrite', (f) => f.delete(name)); },
  removeAll: async (prefix) => { await ask('readwrite', (f) => f.delete(IDBKeyRange.bound(prefix, `${prefix}\uffff`))); },
  startVoice: never, stopVoice: never, play: never, silence: () => {},
};
