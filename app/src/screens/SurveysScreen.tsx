import { useCallback, useEffect, useState } from 'react';
import { Pressable, Text, TextInput, View } from 'react-native';
import type { ScannerLink, SurveyList } from '../link.ts';
import { Button, Card, color, s } from '../ui.tsx';
import { duration, size, type Survey } from '../view.ts';

const when = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString() : 'time unknown');

export function SurveysScreen({ link, online }: { link: ScannerLink | null; online: boolean }) {
  const [list, setList] = useState<SurveyList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<{ id: string; name: string } | null>(null);

  const load = useCallback(async () => {
    if (!link || !online) return;
    try {
      setList(await link.surveys());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [link, online]);

  useEffect(() => { load(); }, [load]);

  const save = async () => {
    if (!link || !editing) return;
    try {
      await link.rename(editing.id, editing.name);
      setEditing(null);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <>
      <Text style={s.heading}>Surveys on the scanner</Text>
      {!online && <Text style={s.dim}>Connect to the scanner to see its surveys.</Text>}
      {error && <Text testID="error" style={[s.text, { color: '#ffd180' }]}>{error}</Text>}
      {list && !list.available && <Text style={s.text}>The USB stick is missing.</Text>}
      {list?.available && !list.writable && <Text style={s.text}>Names cannot be saved: the USB stick cannot be written.</Text>}
      {list?.available && list.surveys.length === 0 && <Text style={s.dim}>Nothing recorded yet.</Text>}
      {list?.surveys.map((survey: Survey) => (
        <Card key={survey.id}>
          {editing?.id === survey.id ? (
            <>
              <TextInput testID="rename" style={s.input} value={editing.name} autoFocus maxLength={100} placeholder="Name"
                placeholderTextColor={color.dim} onChangeText={(name) => setEditing({ id: survey.id, name })} onSubmitEditing={save} />
              <View style={s.buttons}>
                <Button label="Cancel" onPress={() => setEditing(null)} />
                <Button testID="save" label="Save" tone="good" onPress={save} />
              </View>
            </>
          ) : (
            <Pressable accessibilityRole="button" accessibilityLabel={`Rename ${survey.name ?? 'unnamed survey'}`}
              onPress={() => setEditing({ id: survey.id, name: survey.name ?? '' })}>
              <Text style={s.heading}>{survey.name ?? 'Unnamed'}</Text>
              <Text style={s.dim}>
                {when(survey.phone_started_at ?? survey.started_at)}{'\n'}
                {survey.kind === 'still' ? 'Still scan' : 'Recording'}{survey.active ? ', running' : `, ${duration(survey.duration_s)}`}
                {`, ${survey.files} files, ${size(survey.bytes)}`}
                {survey.interrupted ? '\nInterrupted' : ''}
              </Text>
            </Pressable>
          )}
        </Card>
      ))}
      {online && <Button label="Refresh" onPress={load} />}
    </>
  );
}
