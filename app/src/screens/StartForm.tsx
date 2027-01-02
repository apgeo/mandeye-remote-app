import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';
import { EarlierMap } from '../EarlierMap.tsx';
import { Unheard } from '../SoundBar.tsx';
import { sounds } from '../sounds'; // without extension: sounds.web.ts takes its place in a browser
import { StillHint } from '../StillHint.tsx';
import { Button, Card, s } from '../ui.tsx';
import type { Command, Details } from '../view.ts';
import { type Check, checkSummary } from '../workflow.ts';
import { DetailsForm, type Drafts, type Filled } from './DetailsForm.tsx';

export type Remembered = { project: string; team: string };

/** Name and circumstances of the next recording. Nothing here is required.
 *  @param after the summary of the last one is above, which has a name too */
export function StartForm(p: {
  after: boolean; can: Record<Command, boolean>; busy: boolean; checks: Check[]; suggest: (project: string) => string; remembered: Remembered; drafts: Drafts;
  onStart: (command: 'start' | 'still', details: Details) => void;
}) {
  const typed = p.drafts.get('start') ?? {};
  const setTyped = (next: Partial<Filled>) => p.drafts.set('start', next);
  const [more, setMore] = useState(false);
  const [confirm, setConfirm] = useState<'start' | 'still' | null>(null);
  const project = typed.project ?? p.remembered.project;
  const value: Filled = { project, team: typed.team ?? p.remembered.team, note: typed.note ?? '', name: typed.name ?? p.suggest(project) };
  const summary = checkSummary(p.checks);

  const press = (command: 'start' | 'still') => {
    if (summary.tone === 'bad' && confirm !== command) return setConfirm(command);
    if (confirm === command) sounds()?.quiet(); // seen, and started anyway: no alarm about it
    setConfirm(null);
    p.onStart(command, value);
  };
  const about = [value.project, value.team].filter(Boolean).join(' · ');
  return (
    <>
      <Card>
        {p.after && <Text style={s.heading}>Next recording</Text>}
        <DetailsForm fields={['name']} value={value} onChange={({ name }) => setTyped({ ...typed, name })} />
        <Pressable testID="more" accessibilityRole="button" accessibilityState={{ expanded: more }} style={{ minHeight: 40, justifyContent: 'center' }} onPress={() => setMore(!more)}>
          <Text style={s.dim}>{more ? 'Less' : about ? `${about}. Change` : 'Add cave, team or a note'}</Text>
        </Pressable>
        {more && <DetailsForm fields={['project', 'team', 'note']} value={value} onChange={(next) => setTyped({ ...next, name: typed.name })} />}
      </Card>
      {confirm && summary.tone === 'bad' && <Text testID="confirm" accessibilityLiveRegion="assertive" style={[s.text, { color: '#ffd180' }]}>{summary.text}. The recording may be useless. Press again to start anyway.</Text>}
      <View style={s.buttons}>
        <Button icon={confirm === 'start' ? undefined : 'start'} testID="start" big tone={confirm === 'start' ? 'warning' : 'good'} label={confirm === 'start' ? 'Start anyway' : 'Start'} disabled={p.busy || !p.can.start} onPress={() => press('start')} />
        <Button icon={confirm === 'still' ? undefined : 'still'} testID="still" big tone={confirm === 'still' ? 'warning' : 'active'} label={confirm === 'still' ? 'Scan anyway' : 'Still scan'} disabled={p.busy || !p.can.still} onPress={() => press('still')} />
      </View>
      {/* These change by themselves, so they must not move the buttons above. */}
      <Unheard />
      <EarlierMap />
      <StillHint before />
    </>
  );
}
