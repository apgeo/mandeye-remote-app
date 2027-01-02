import { useEffect, useRef } from 'react';

/** Takes away the bars of the browser while it is on. An iPhone does not allow it; then the map only fills the page. onEnd: left with the browser's own means, such as Esc */
export function useWholeScreen(on: boolean, onEnd: () => void) {
  const end = useRef(onEnd);
  end.current = onEnd;
  useEffect(() => {
    if (!on) return;
    let gone = false;
    const change = () => { if (!document.fullscreenElement) end.current(); };
    const asked = document.documentElement.requestFullscreen?.({ navigationUI: 'hide' });
    asked?.then(() => {
      if (gone) document.exitFullscreen().catch(() => {});
      else document.addEventListener('fullscreenchange', change);
    }).catch(() => {});
    return () => {
      gone = true;
      document.removeEventListener('fullscreenchange', change);
      if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    };
  }, [on]);
}
