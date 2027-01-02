import { useEffect, useRef, useState } from 'react';
import { Platform, Text, TextInput, View } from 'react-native';
import { Button, color, s } from '../ui.tsx';
import { kinds, type Workflow, WORKFLOW } from '../workflow.ts';

const SWITCHES = [['checklist', 'Checks before the start'], ['suggestNames', 'Suggest the next name'], ['summary', 'Summary after a recording'], ['check', 'Check after each recording'], ['mapFromStart', 'Map from the start of the recording']] as const;

export function WorkflowSettings({ value, onChange }: { value: Workflow; onChange: (w: Workflow) => void }) {
  const [marks, setMarks] = useState(value.marks.join(', '));
  const keep = () => { if (kinds(marks).join() !== value.marks.join()) onChange({ ...value, marks: kinds(marks) }); };
  const newest = useRef(keep);
  newest.current = keep;
  useEffect(() => () => newest.current(), []); // another tab is opened while the field still has the focus
  return (
    <>
      <Text style={s.heading}>Survey</Text>
      {SWITCHES.map(([key, label]) => (
        <Button key={key} testID={`set-${key}`} label={`${label}: ${value[key] ? 'on' : 'off'}`} tone={value[key] ? 'active' : 'quiet'} onPress={() => onChange({ ...value, [key]: !value[key] })} />
      ))}
      <Text style={s.dim}>Buttons for marks, separated by commas</Text>
      <TextInput testID="set-marks" style={s.input} value={marks} onChangeText={setMarks} placeholder={WORKFLOW.marks.join(', ')} placeholderTextColor={color.dim}
        onBlur={() => { keep(); setMarks(kinds(marks).join(', ')); }} />
      <Text style={s.dim}>Point out when less recording time is left than</Text>
      <View style={s.buttons}>
        {[30, 60, 120, 240].map((n) => <Button key={n} label={n < 60 ? `${n} min` : `${n / 60} h`} tone={value.minMinutes === n ? 'active' : 'quiet'} onPress={() => onChange({ ...value, minMinutes: n })} />)}
      </View>
      <Text style={s.dim}>Point out when the scanner's clock is wrong by more than</Text>
      <View style={s.buttons}>
        {[10, 60, 600].map((n) => <Button key={n} label={n < 60 ? `${n} s` : `${n / 60} min`} tone={value.maxClockS === n ? 'active' : 'quiet'} onPress={() => onChange({ ...value, maxClockS: n })} />)}
      </View>
      <Text style={s.dim}>After switching the scanner off, wait before cutting the power</Text>
      <View style={s.buttons}>
        {[10, 20, 40].map((n) => <Button key={n} label={`${n} s`} tone={value.offS === n ? 'active' : 'quiet'} onPress={() => onChange({ ...value, offS: n })} />)}
      </View>
      <Text style={s.dim}>Pictures of marked places. Larger ones take longer to send</Text>
      <View style={s.buttons}>
        {([[1280, 'small'], [2560, 'normal'], [4096, 'large']] as const).map(([n, label]) => <Button key={n} testID={`set-side-${label}`} label={label} tone={value.pictureSide === n ? 'active' : 'quiet'} onPress={() => onChange({ ...value, pictureSide: n })} />)}
      </View>
      {Platform.OS !== 'web' && (
        <>
          <Text style={s.dim}>Copying to the phone: stop waiting when the scanner is out of reach for</Text>
          <View style={s.buttons}>
            {[10, 30, 120].map((n) => <Button key={n} label={n < 60 ? `${n} min` : `${n / 60} h`} tone={value.copyWaitMin === n ? 'active' : 'quiet'} onPress={() => onChange({ ...value, copyWaitMin: n })} />)}
          </View>
        </>
      )}
    </>
  );
}
