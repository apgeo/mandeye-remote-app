import { useEffect, useRef, useState } from 'react';
import { AppState, Text } from 'react-native';
import { odometry } from './odometry'; // without extension: odometry.web.ts takes its place in a browser
import { type OdometryState, type Still, stillBefore, stillNow } from './odometryTypes.ts';
import { s, TONE } from './ui.tsx';

/** One short line about standing still, or nothing. @param before on the screen from which a recording is started */
export function StillHint({ before }: { before?: boolean }) {
  const [still, setStill] = useState<Still>(null);
  const last = useRef({ open: false, over: null as number | null });
  useEffect(() => {
    const o = odometry();
    if (!o) return;
    const repairs = (state: OdometryState) => state.open.some((e) => e.kind === 'lost' || e.kind === 'tilt');
    const look = () => {
      const state = o.state();
      if (!state.available || state.where === 'scanner') return setStill(null);
      const { rest } = o.settings().all;
      const open = repairs(state);
      if (last.current.open && !open) last.current.over = Date.now();
      last.current.open = open;
      setStill(before ? stillBefore(state, rest) : stillNow(state, rest, last.current.over && (Date.now() - last.current.over) / 1000));
    };
    let timer: ReturnType<typeof setInterval> | undefined;
    const run = (on: boolean) => {
      clearInterval(timer);
      timer = on ? setInterval(look, 500) : undefined;
      if (before) o.beforeStart(on);
    };
    run(AppState.currentState !== 'background');
    const active = AppState.addEventListener('change', (state) => run(state !== 'background'));
    return () => {
      active.remove();
      run(false);
    };
  }, [before]);
  if (!still) return null;
  return <Text testID="still-hint" accessibilityLiveRegion="polite" style={[s.text, { textAlign: 'center', padding: 8, borderRadius: 10, backgroundColor: TONE[still.tone].back, color: TONE[still.tone].text }]}>{still.text}</Text>;
}
