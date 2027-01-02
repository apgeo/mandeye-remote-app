import AsyncStorage from '@react-native-async-storage/async-storage';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, KeyboardAvoidingView, PermissionsAndroid, Platform, Pressable, ScrollView, type ScrollViewInstance, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
// Without extension: in a browser link.web.ts, opened.web.ts, sounds.web.ts and way.web.ts take the place of these.
import { connect, demo, type ScannerLink, type Snapshot } from './src/link';
import { followWay, placeAt } from './src/way';
import { OdometryBanner } from './src/OdometryMessages.tsx';
import { QuietBar, SoundsMoved } from './src/SoundBar.tsx';
import { sounds } from './src/sounds';
import { onOpened, opened } from './src/opened';
import { Refused } from './src/calls.ts';
import type { Connection } from './src/connect.ts';
import type { Filled } from './src/screens/DetailsForm.tsx';
import { Icon, IconMode, LOOK_MS, Tips, useIcons, useTip } from './src/icons.tsx';
import { LiveScreen } from './src/screens/LiveScreen.tsx';
import { MainScreen } from './src/screens/MainScreen.tsx';
import { type Mode, SettingsScreen } from './src/screens/SettingsScreen.tsx';
import { SurveysScreen } from './src/screens/SurveysScreen.tsx';
import { color, TONE } from './src/ui.tsx';
import { useBook } from './src/useBook.ts';
import { silent } from './src/versions.ts';
import { readScanners, renamed, sameScanner, withScanner } from './src/scanners.ts';
import { criticalLine, type Frame, isBusy, type Info } from './src/view.ts';
import { useWholeScreen } from './src/wholeScreen'; // without extension, as above
import { readWorkflow } from './src/workflow.ts';

const TABS = ['Scanner', 'View', 'Surveys', 'Settings'] as const;
const TAB_ICON = { Scanner: 'scanner', View: 'view', Surveys: 'surveys', Settings: 'settings' } as const;
const NOTHING: Snapshot = { link: 'off', status: null };
const mayNotify = () => Platform.OS !== 'android' || Platform.Version < 33
  ? Promise.resolve(true) : PermissionsAndroid.check(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);

export default function App() {
  const [tab, setTab] = useState<(typeof TABS)[number]>('Scanner');
  const [mode, setMode] = useState<Mode | null>(null); // null: settings not read yet
  const [lostAfter, setLostAfter] = useState(60);
  const [link, setLink] = useState<ScannerLink | null>(null);
  const [now, setNow] = useState(NOTHING);
  const [seenAt, setSeenAt] = useState(Date.now());
  const [notifications, setNotifications] = useState(true);
  const [workflow, setWorkflow] = useState(readWorkflow(null));
  const [remembered, setRemembered] = useState({ project: '', team: '' });
  const [finished, setFinished] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [mapSince, setMapSince] = useState(0);
  const [icons, setIcons] = useState(false);
  const [frame, setFrame] = useState<Frame>('all');
  const full = frame === 'full' && tab === 'View' && mode?.kind === 'scanner';
  useWholeScreen(full, () => setFrame('all'));
  useEffect(() => { if (frame === 'full' && !full) setFrame('all'); }, [frame, full]); // another tab was opened by a warning
  useEffect(() => { AsyncStorage.getItem('icons').then((x) => setIcons(x === 'true')).catch(() => {}); }, []);
  const [scanners, setScanners] = useState<Connection[]>([]);
  const known = useRef<Connection[]>([]);
  const unread = useRef(false); // the list on this phone could not be read, so it must not be written over
  const [info, setInfo] = useState<Info | null>(null);
  const [infoCurrent, setInfoCurrent] = useState(false); // asked for since the recording program answers
  const [offAt, setOffAt] = useState<number | null>(null);
  const [asked, setAsked] = useState<Mode | null>(null);
  const page = useRef<ScrollViewInstance>(null);
  const used = useRef(link);
  used.current = link;
  const [typed, setTyped] = useState<Record<string, Partial<Filled>>>({});
  const drafts = { get: (key: string) => typed[key], set: (key: string, value: Partial<Filled> | null) => setTyped(({ [key]: _, ...rest }) => (value ? { ...rest, [key]: value } : rest)) };
  const { book, refresh, checking } = useBook(link, now, mode?.kind === 'scanner' ? mode.connection.name : '', mode?.kind === 'demo', finished, info && !!info.can?.includes('media'), workflow.pictureSide);
  const recording = now.status?.recording ?? null;
  const current = recording?.survey_id ?? null;
  const running = useRef<string | null>(null);
  const followed = recording && workflow.mapFromStart && mode?.kind === 'scanner' && info?.can?.includes('way') ? mode.connection : null;
  useEffect(() => (followed ? followWay(followed) : undefined), [followed]);
  useEffect(() => {
    if (!current || mode?.kind !== 'scanner') return;
    const timer = setInterval(() => book.findPlaces(now.link === 'online' ? link : null, book.running(current), placeAt), 2000);
    return () => clearInterval(timer);
  }, [book, link, now.link, current, mode?.kind]);
  const leaving = useRef<Connection | null>(null); // the scanner in use, while it is recording
  leaving.current = isBusy(now.status) && mode?.kind === 'scanner' ? mode.connection : null;

  const askNotifications = useCallback(async () => {
    if (Platform.OS === 'android' && Platform.Version >= 33) await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
    setNotifications(await mayNotify());
  }, []);

  const keepScanners = useCallback((list: Connection[]) => {
    known.current = list;
    setScanners(list);
    if (Platform.OS === 'web') return; // in a browser every scanner has its own page
    (async () => {
      if (unread.current) {
        const missing = readScanners(await AsyncStorage.getItem('scanners'), null).filter((c) => !known.current.some((x) => sameScanner(x, c)));
        unread.current = false;
        known.current = [...missing, ...known.current];
        setScanners(known.current);
      }
      await AsyncStorage.setItem('scanners', JSON.stringify(known.current));
    })().catch(() => {});
  }, []);

  const change = useCallback((given: Mode) => {
    let next = given;
    if (given.kind === 'scanner') {
      const { list, connection } = withScanner(known.current, given.connection);
      keepScanners(list);
      next = { kind: 'scanner', connection };
    }
    setMode(next);
    AsyncStorage.setItem('mode', JSON.stringify(next)).catch(() => {});
    setTab(next.kind === 'none' ? 'Settings' : 'Scanner');
    if (next.kind === 'scanner') askNotifications();
  }, [askNotifications, keepScanners]);

  useEffect(() => {
    (async () => {
      const failed = () => { unread.current = true; return [null, null, null]; };
      const [savedMode, savedWait, connection] = await Promise.all([AsyncStorage.getItem('mode'), AsyncStorage.getItem('lostAfter'), opened().catch(() => null)])
        .catch(failed);
      if (savedWait) setLostAfter(Number(savedWait));
      const [steps, last, list] = await Promise.all([AsyncStorage.getItem('workflow'), AsyncStorage.getItem('remembered'), AsyncStorage.getItem('scanners')]).catch(failed);
      setWorkflow(readWorkflow(steps));
      if (last) setRemembered(JSON.parse(last));
      const saved: Mode = savedMode ? JSON.parse(savedMode) : { kind: 'none' };
      if (Platform.OS !== 'web' && !unread.current) keepScanners(readScanners(list, saved.kind === 'scanner' ? saved.connection : null));
      if (connection) change({ kind: 'scanner', connection });
      else {
        setMode(saved);
        if (saved.kind === 'none') setTab('Settings');
      }
      setNotifications(await mayNotify());
    })();
    const end = onOpened((connection) => {
      const next: Mode = { kind: 'scanner', connection };
      if (!leaving.current || sameScanner(leaving.current, connection)) return change(next);
      setAsked(next);
      setTab('Settings');
    });
    const active = AppState.addEventListener('change', (state) => { if (state === 'active') mayNotify().then(setNotifications); });
    return () => { end(); active.remove(); };
  }, [change, keepScanners]);

  useEffect(() => {
    if (!mode || mode.kind === 'none') {
      setLink(null);
      setNow(NOTHING);
      return;
    }
    const next = mode.kind === 'demo' ? demo() : connect(mode.connection, lostAfter);
    setLink(next);
    let seen: Snapshot['status'] = null;
    return next.watch((snapshot) => {
      if (snapshot.status && JSON.stringify(snapshot.status) !== JSON.stringify(seen)) {
        seen = snapshot.status;
        setSeenAt(snapshot.at ?? Date.now());
      }
      setNow(snapshot);
    });
  }, [mode, lostAfter]);

  useEffect(() => {
    if (now.link !== 'online' || !now.status) return;
    if (running.current && running.current !== current) setFinished(running.current);
    running.current = current;
  }, [now.link, now.status, current]);
  useEffect(() => { running.current = null; setFinished(null); setOpen(null); setTyped({}); setOffAt(null); setInfo(null); setAsked(null); }, [mode]);
  const quiet = silent(now.status);
  useEffect(() => {
    setInfoCurrent(false);
    if (!link || now.link !== 'online') return;
    let open = true;
    let again: ReturnType<typeof setTimeout>;
    const ask = () => link.info().then((i) => { if (open) { setInfo(i); setInfoCurrent(!quiet); } }).catch((e) => { // older software: what it cannot do is not offered
      if (open && !(e instanceof Refused)) again = setTimeout(ask, 5000);
    });
    ask();
    return () => { open = false; clearTimeout(again); };
  }, [link, now.link, quiet]);

  const store = (key: string, value: unknown) => { AsyncStorage.setItem(key, JSON.stringify(value)).catch(() => {}); };
  const onRename = (c: Connection, name: string) => {
    const list = renamed(known.current.some((x) => sameScanner(x, c)) ? known.current : [...known.current, c], c, name); // a browser keeps no list
    keepScanners(list);
    const used = mode?.kind === 'scanner' && sameScanner(mode.connection, c) && list.find((x) => sameScanner(x, c));
    if (used) {
      const next: Mode = { kind: 'scanner', connection: used };
      setMode(next);
      AsyncStorage.setItem('mode', JSON.stringify(next)).catch(() => {});
    }
  };
  const onMode = (next: Mode) => {
    if (next.kind !== 'scanner') link?.stop(); // ends the background service
    change(next);
  };

  const critical = tab === 'Scanner' ? null : criticalLine(now.link, now.status);
  return (
    <SafeAreaProvider><IconMode value={icons}>
      <SafeAreaView style={a.screen} onTouchStart={() => sounds()?.touched()}>
        <StatusBar style="light" />
        <KeyboardAvoidingView style={a.screen} behavior="padding">
          {critical && (
            <Pressable testID="critical" accessibilityRole="button" accessibilityLiveRegion="assertive" accessibilityLabel={`${critical}. Show details`}
              style={a.critical} onPress={() => setTab('Scanner')}>
              <Text style={a.criticalText}>{critical}</Text>
              <Text style={a.criticalMore}>Tap for details</Text>
            </Pressable>
          )}
          {!full && <SoundsMoved />}
          <OdometryBanner serious={full} />
          {tab === 'View' ? <LiveScreen frame={frame} onFrame={setFrame} possible={mode?.kind === 'scanner'} online={now.link === 'online'} book={book} kinds={workflow.marks}
            recording={recording && current ? { page: book.running(current), at: () => recording.elapsed_s + Math.max(0, (Date.now() - seenAt) / 1000) } : null}
            onMark={(id, mark) => current && book.mark(now.link === 'online' ? link : null, book.running(current), id, mark)} followed={!!followed} mapSince={mapSince} onNewMap={() => setMapSince(Date.now())}
            rest={now.status?.lidar_rest ?? null} onWake={link && info?.can?.includes('wake') ? () => link.wake() : undefined} /> : <ScrollView ref={page} contentContainerStyle={a.body} keyboardShouldPersistTaps="handled">
            {mode?.kind === 'demo' && tab === 'Scanner' && <Text style={a.demo}>DEMO</Text>}
            {tab === 'Scanner' && <MainScreen link={link} now={now} seenAt={seenAt} book={book} workflow={workflow} remembered={remembered}
              onRemember={(r) => { setRemembered(r); if (mode?.kind === 'scanner') store('remembered', r); }} drafts={drafts} checking={checking} finished={finished} onFinished={setFinished} onDetails={(key) => { setOpen(key); setTab('Surveys'); }}
              canCheck={!!info?.can?.includes('check')} canOff={!!info?.can?.includes('power-off')} offAt={offAt} onOff={(at) => { if (link === used.current) setOffAt(at); }} />}
            {tab === 'Surveys' && <SurveysScreen book={book} link={link} online={now.link === 'online'} refresh={refresh} copy={!!info?.can?.includes('copy')} check={!!info?.can?.includes('check')} files={!!info?.can?.includes('files')} onTop={() => page.current?.scrollTo({ y: 0, animated: false })} copyWait={workflow.copyWaitMin} several={scanners.length > 1} drafts={drafts} open={open} onOpen={setOpen} />}
            {tab === 'Settings' && mode && (
              <SettingsScreen mode={mode} onMode={onMode} link={link} online={now.link === 'online'} status={now.status} scanners={scanners} info={info} infoCurrent={infoCurrent} busy={isBusy(now.status)} asked={asked} onTop={() => page.current?.scrollTo({ y: 0, animated: false })} onAsk={setAsked} onRename={onRename}
                onRemove={(c) => keepScanners(known.current.filter((x) => !sameScanner(x, c)))} lostAfter={lostAfter} notifications={notifications} onNotifications={askNotifications}
                icons={icons} onIcons={(on) => { setIcons(on); store('icons', on); }} workflow={workflow} onWorkflow={(w) => { setWorkflow(w); store('workflow', w); }}
                onLostAfter={(w) => { setLostAfter(w); AsyncStorage.setItem('lostAfter', String(w)).catch(() => {}); }} />
            )}
          </ScrollView>}
        </KeyboardAvoidingView>
        <QuietBar />
        {!full && <View style={a.tabs} accessibilityRole="tablist">{TABS.map((t) => <Tab key={t} name={t} selected={tab === t} onPress={() => setTab(t)} />)}</View>}
      </SafeAreaView>
      <Tips />
    </IconMode></SafeAreaProvider>
  );
}

function Tab({ name, selected, onPress }: { name: (typeof TABS)[number]; selected: boolean; onPress: () => void }) {
  const icons = useIcons();
  const tip = useTip(name);
  return (
    <Pressable {...(icons ? tip : {})} testID={`tab-${name}`} accessibilityRole="tab" accessibilityLabel={name} accessibilityState={{ selected }} aria-selected={selected} style={[a.tab, icons && a.low]} onPress={onPress}
      delayLongPress={LOOK_MS} onLongPress={icons ? () => {} : undefined}>
      {icons ? <Icon name={TAB_ICON[name]} tint={selected ? color.key : color.dim} /> : <Text style={[a.tabText, selected && a.selected]}>{name}</Text>}
    </Pressable>
  );
}

const a = StyleSheet.create({
  screen: { flex: 1, backgroundColor: color.back },
  body: { padding: 16, gap: 14, ...Platform.select({ web: { width: '100%', maxWidth: 640, alignSelf: 'center' } }) },
  demo: { color: '#ffd180', textAlign: 'center', fontWeight: '700', letterSpacing: 2 },
  critical: { backgroundColor: TONE.bad.back, padding: 12, alignItems: 'center', gap: 2 },
  criticalText: { color: TONE.bad.text, fontSize: 20, fontWeight: '700', textAlign: 'center' },
  criticalMore: { color: TONE.bad.text, fontSize: 15 },
  tabs: { flexDirection: 'row', borderTopWidth: 1, borderColor: color.line },
  tab: { flex: 1, minHeight: 58, alignItems: 'center', justifyContent: 'center' },
  low: { minHeight: 48 },
  tabText: { color: color.dim, fontSize: 16 },
  selected: { color: color.key, fontWeight: '700' },
});
