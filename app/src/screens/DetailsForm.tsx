import { Text, TextInput, View } from 'react-native';
import { color, s } from '../ui.tsx';
import type { Details, Survey } from '../view.ts';

export type Filled = Required<Details>;
const FIELDS: { key: keyof Filled; label: string; max: number }[] = [
  { key: 'name', label: 'Name', max: 100 }, { key: 'project', label: 'Cave or project', max: 100 },
  { key: 'team', label: 'Team', max: 200 }, { key: 'note', label: 'Note', max: 4000 },
];

/** Typed, but not saved yet: by survey, and 'start' for the next one. Kept while other tabs are open. */
export type Drafts = { get: (key: string) => Partial<Filled> | undefined; set: (key: string, value: Partial<Filled> | null) => void };

export const filled = (x: Pick<Survey, keyof Filled>): Filled => ({ name: x.name ?? '', project: x.project ?? '', team: x.team ?? '', note: x.note ?? '' });

export function DetailsForm(p: { value: Filled; onChange: (v: Filled) => void; fields?: (keyof Filled)[] }) {
  return FIELDS.filter((f) => !p.fields || p.fields.includes(f.key)).map((f) => (
    <View key={f.key} style={{ gap: 4 }}>
      <Text style={s.dim}>{f.label}</Text>
      <TextInput testID={f.key} accessibilityLabel={f.label} value={p.value[f.key]} maxLength={f.max} multiline={f.key === 'note'} placeholderTextColor={color.dim}
        style={[s.input, f.key === 'note' && { minHeight: 90, paddingVertical: 10, textAlignVertical: 'top' }]} onChangeText={(text) => p.onChange({ ...p.value, [f.key]: text })} />
    </View>
  ));
}
