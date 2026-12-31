import { useEffect, useRef, useState } from 'react';
import { AppState, PermissionsAndroid, Pressable, Text, Vibration } from 'react-native';
import { mediaFiles } from './mediaFiles'; // without extension: a browser takes mediaFiles.web.ts
import { s, TONE } from './ui.tsx';

const FAR = { top: 400, bottom: 400, left: 400, right: 400 }; // the finger may move while it holds the button

/** Records as long as it is held. What was said is kept, also when the app leaves the screen meanwhile. recorder: for something else than voice notes */
export function VoiceButton(p: { name: () => string; onVoice: (name: string, voice: { bytes: number; seconds: number }) => Promise<void>; onProblem: (text: string | null) => void;
  recorder?: { start: (name: string) => Promise<void>; stop: () => Promise<{ bytes: number; seconds: number } | null> } }) {
  const [talking, setTalking] = useState(false);
  const held = useRef(false);
  const running = useRef<{ name: string; keep: typeof p.onVoice } | null>(null);

  const end = async () => {
    held.current = false;
    const mine = running.current;
    if (!mine) return;
    running.current = null;
    setTalking(false);
    try {
      const voice = await (p.recorder?.stop ?? mediaFiles.stopVoice)();
      if (voice) await mine.keep(mine.name, voice);
      else p.onProblem('Too short. Hold the button while you talk.');
    } catch (e) {
      p.onProblem(`Not kept: ${e instanceof Error ? e.message : String(e)}`);
    }
  };
  const begin = async () => {
    if (running.current) return;
    held.current = true;
    p.onProblem(null);
    try {
      if (!(await PermissionsAndroid.check(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO))) {
        held.current = false; // Android's question takes the finger off the button
        const answer = await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.RECORD_AUDIO);
        return p.onProblem(answer === 'granted' ? 'Now hold the button while you talk.' : 'This needs the microphone. Allow it in the settings of Android.');
      }
      if (!held.current) return p.onProblem('Too short. Hold the button while you talk.');
      const mine = { name: p.name(), keep: p.onVoice };
      await (p.recorder?.start ?? mediaFiles.startVoice)(mine.name);
      running.current = mine;
      setTalking(true);
      Vibration.vibrate(40); // felt also with gloves: talk now
      if (!held.current) await end();
    } catch (e) {
      p.onProblem(`The microphone cannot be used: ${e instanceof Error ? e.message : String(e)}`);
    }
  };
  const newest = useRef(end);
  newest.current = end;
  useEffect(() => {
    const away = AppState.addEventListener('change', (state) => { if (state === 'background') newest.current(); });
    return () => { away.remove(); newest.current(); };
  }, []);

  if (!mediaFiles.voice) return null;
  const tone = TONE[talking ? 'bad' : 'active'];
  const label = talking ? 'Recording, let go to keep' : 'Hold to talk';
  return (
    <Pressable testID="voice-add" accessibilityRole="button" accessibilityLabel={label} style={[s.button, { backgroundColor: tone.back }]}
      cancelable={false} blockNativeResponder pressRetentionOffset={FAR} onPressIn={begin} onPressOut={end}
      accessibilityActions={[{ name: 'activate' }]} onAccessibilityAction={() => (running.current ? end() : begin())}>
      <Text style={[s.buttonText, { color: tone.text }]}>{label}</Text>
    </Pressable>
  );
}
