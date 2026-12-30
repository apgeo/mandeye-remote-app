import { saveText } from './save.web.ts';

/** Saves the text as a file: a page without https may not hand anything to another app. */
export async function share(title: string, text: string) {
  await saveText(title, text);
}
