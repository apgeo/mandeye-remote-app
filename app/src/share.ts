import { Share } from 'react-native';

/** Hands text to another app. In a browser share.web.ts takes this file's place. */
export async function share(title: string, text: string) {
  await Share.share({ title, message: text });
}
