import { requireNativeModule } from 'expo';

/** Writes a text file to the phone's Download/MANDEYE, see Copier.kt. In a browser save.web.ts takes this file's place. @return where it is */
export const saveText = (name: string, text: string): Promise<string> =>
  requireNativeModule<{ saveText(name: string, text: string): Promise<string> }>('ScannerLink').saveText(name, text);
