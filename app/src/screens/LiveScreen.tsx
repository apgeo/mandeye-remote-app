import { useState } from 'react';
import type { Book } from '../book.ts';
import { newMark } from '../book.ts';
import { StyleSheet, Text, View } from 'react-native';
import { LiveView } from '../LiveView'; // without extension: LiveView.web.tsx takes its place in a browser
import { odometry } from '../odometry'; // without extension: odometry.web.ts takes its place in a browser
import { useLoop, useMoved } from '../LoopPanel.tsx';
import { ProblemList, useProblems } from '../OdometryMessages.tsx';
import type { Drawn } from '../live/measuring.ts';
import { mapBegan } from '../odometryTypes.ts';
import { Button, color, s, TONE } from '../ui.tsx';
import { type CommandResult, liveHint, type LiveInfo, mapHint, marksWithoutPlace, rejection, type Status } from '../view.ts';
import { Attachments } from './Attachments.tsx';
import { DistancePanel, useDistances } from './Distances.tsx';
import { placeAt } from '../way'; // without extension: way.web.ts takes its place in a browser
import { useViewLimits } from './MapSettings.tsx';
import { ViewNotes } from './ViewNotes.tsx';

const NOTHING: LiveInfo = { state: 'connecting', pictures: 0, points: 0, missed: 0, tracking: 0, breaks: 0, walked: 0 };

/** What the lidar sees now, or the map that grows while walking. */
export function LiveScreen(p: { possible: boolean; online: boolean; book: Book; kinds: string[]; recording: { page: string; at: () => number } | null; followed: boolean; mapSince: number; onNewMap: () => void;
  onMark: (id: string, mark: ReturnType<typeof newMark>['mark']) => void; rest: Status['lidar_rest']; onWake?: () => Promise<CommandResult> }) {
  const [info, setInfo] = useState(NOTHING);
  const [source, setSource] = useState<'now' | 'map'>('now');
  const [from, setFrom] = useState<'behind' | 'top'>('behind');
  const [mapNumber, setMapNumber] = useState(0);
  const [pictureNumber, setPictureNumber] = useState(0);
  const [said, setSaid] = useState('');
  const [marked, setMarked] = useState<{ id: string; kind: string } | null>(null);
  const [marking, setMarking] = useState(false);
  const [drawn, setDrawn] = useState<Drawn | null>(null);
  const [followNumber, setFollowNumber] = useState(0);
  const limits = useViewLimits();
  const since = mapBegan(p.mapSince, odometry()?.state()); // asked with every "onInfo", so twice a second
  const problems = useProblems().filter((e) => Date.parse(e.time) >= since); // an earlier map has other places
  const { recording } = p;
  // Places of an earlier map would be shown in the wrong spot.
  const set = recording ? p.book.marks(recording.page) : [];
  const marks = set.filter((m) => m.place && Date.parse(m.phone_time ?? '') >= since).map((m) => ({ time: m.phone_time!, place: m.place! }));
  const found = problems.flatMap((e) => (e.x === null || e.y === null || e.z === null ? [] : [{ time: e.time, place: [e.x, e.y, e.z] }]));
  const places = useMoved([...marks, ...found]).map((place, i) => (i < marks.length ? place : [...place, 1]));
  const distances = useDistances(`${since} ${useLoop()?.changes ?? 0}`, info.map, source === 'map');
  if (!p.possible) return <View style={v.empty}><Text style={s.text}>The view of the lidar needs a real scanner.</Text></View>;
  const hint = source === 'map' ? mapHint(info, p.online, p.rest) : { text: liveHint(info, p.online, p.rest), tone: 'quiet' as const };
  const show = (next: 'now' | 'map') => { setInfo(NOTHING); setSource(next); setSaid(''); setMarked(null); };
  // The picture may be behind the way, and while a map is loading it shows where the scanner was at the beginning of that.
  const placeNow = () => {
    const phone = odometry()?.state();
    if (p.followed || (phone?.available && phone.where !== 'scanner')) return p.online ? placeAt(Date.now()) : null;
    return (source === 'map' && info.state === 'live' && info.tracking === 1 && info.loading === undefined && info.place) || null;
  };
  const mark = (kind: string) => {
    const made = newMark(kind, recording!.at(), placeNow());
    p.onMark(made.id, made.mark);
    setMarked({ id: made.id, kind });
    setMarking(false);
  };
  const [asked, setAsked] = useState(false);
  const wake = async () => {
    setAsked(true);
    try {
      setSaid(rejection(await p.onWake!()) ?? '');
    } catch {
      setSaid('No answer from the scanner.');
    } finally {
      setAsked(false);
    }
  };
  const keep = async (data: string) => {
    setPictureNumber(0); // or a view that is made again would take another one
    setMarked(null);
    if (recording) setSaid(await p.book.addPicture(recording.page, data) ? 'Picture kept with the survey' : 'The picture could not be kept');
  };
  return (
    <View style={v.all}>
      <Text testID="live" accessibilityLiveRegion="polite" style={[s.text, v.hint, source === 'map' && { backgroundColor: TONE[hint.tone].back, color: TONE[hint.tone].text }]}>{hint.text}</Text>
      {p.online && p.rest === 'resting' && p.onWake && <View style={v.buttons}><Button testID="wake" tone="active" label="Wake the lidar" disabled={asked} onPress={wake} /></View>}
      <View style={v.all}>
        <LiveView source={source} mapNumber={mapNumber} pointsPerSecond={40000} seconds={1} from={from} onInfo={setInfo}
          marks={places} pictureNumber={pictureNumber} onPicture={keep}
          limits={limits} onDrawn={setDrawn} measuring={distances.on} measured={distances.places} onPick={distances.pick} followNumber={followNumber} />
        {source === 'map' && <ViewNotes drawn={drawn} onFollow={() => setFollowNumber(followNumber + 1)} />}
      </View>
      {source === 'map' && set.length > marks.length && <Text testID="no-place" style={[s.text, v.hint]}>{marksWithoutPlace(set.length - marks.length)}</Text>}
      {source === 'map' && <ProblemList seen={problems} />}
      {((marked && recording) || !!said) && <Text testID="said" accessibilityLiveRegion="polite" style={[s.text, v.hint]}>{marked && recording ? `${marked.kind} kept${set.some((m) => m.id === marked.id && m.place) ? '' : ', without a place on the map'}` : said}</Text>}
      {marked && recording && !marking && (
        <View style={v.attach}>
          <Attachments key={marked.id} book={p.book} page={recording.page} mark={marked.id} add />
          <Button testID="marked-done" label="Done" onPress={() => setMarked(null)} />
        </View>
      )}
      {marking && recording && <View style={v.buttons}>{p.kinds.map((k) => <Button key={k} testID={`mark-${k}`} tone="active" label={k} onPress={() => mark(k)} />)}</View>}
      {distances.on ? <DistancePanel {...distances} /> : <View style={v.buttons}>
        <Button testID="source" tone="active" label={source === 'map' ? 'Show now' : 'Show map'} onPress={() => show(source === 'map' ? 'now' : 'map')} />
        <Button testID="from" label={from === 'top' ? 'From behind' : 'From above'} onPress={() => setFrom(from === 'top' ? 'behind' : 'top')} />
        {source === 'map' && <Button testID="new" label="New map" onPress={() => { setInfo(NOTHING); setMapNumber(mapNumber + 1); p.onNewMap(); }} />}
        {recording && <Button testID="mark" label="Mark" onPress={() => setMarking(!marking)} />}
        {source === 'map' && <Button testID="measure" label="Measure" onPress={distances.begin} />}
        {recording && source === 'map' && <Button testID="take-picture" label="Keep picture" onPress={() => setPictureNumber(pictureNumber + 1)} />}
      </View>}
    </View>
  );
}

const v = StyleSheet.create({
  all: { flex: 1 },
  empty: { flex: 1, padding: 16 },
  hint: { textAlign: 'center', padding: 8, color: color.dim },
  attach: { paddingHorizontal: 10, gap: 10 },
  buttons: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, justifyContent: 'center', padding: 10 },
});
