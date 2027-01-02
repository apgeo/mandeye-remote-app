import { requireNativeModule } from 'expo';
import { useEffect } from 'react';

const native = () => requireNativeModule<{ wholeScreen(on: boolean): Promise<void> }>('ScannerLink');

/** Takes away the bars of Android while it is on; a swipe from the edge shows them for a moment. In a browser wholeScreen.web.ts takes this file's place. */
export function useWholeScreen(on: boolean, _onEnd: () => void) {
  useEffect(() => {
    if (!on) return;
    native().wholeScreen(true).catch(() => {});
    return () => { native().wholeScreen(false).catch(() => {}); };
  }, [on]);
}
