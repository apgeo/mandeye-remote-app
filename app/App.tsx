import AsyncStorage from '@react-native-async-storage/async-storage';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, KeyboardAvoidingView, PermissionsAndroid, Platform, Pressable, ScrollView, StyleSheet, Text, View } from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
// Without extension: in a browser link.web.ts and opened.web.ts take the place of these two.
import { connect, demo, type ScannerLink, type Snapshot } from './src/link';
import { OdometryBanner } from './src/OdometryMessages.tsx';
import { onOpened, opened } from './src/opened';
import type { Filled } from './src/screens/DetailsForm.tsx';
import { LiveScreen } from './src/screens/LiveScreen.tsx';
import { MainScreen } from './src/screens/MainScreen.tsx';
import { type Mode, SettingsScreen } from './src/screens/SettingsScreen.tsx';
import { SurveysScreen } from './src/screens/SurveysScreen.tsx';
import { color, TONE } from './src/ui.tsx';
import { useBook } from './src/useBook.ts';
import { criticalLine } from './src/view.ts';
import { readWorkflow } from './src/workflow.ts';

const TABS = ['Scanner', 'View', 'Surveys', 'Settings'] as const;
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
  const [typed, setTyped] = useState<Record<string, Partial<Filled>>>({});
  const drafts = { get: (key: string) => typed[key], set: (key: string, value: Partial<Filled> | null) => setTyped(({ [key]: _, ...rest }) => (value ? { ...rest, [key]: value } : rest)) };
  const { book, refresh, checking } = useBook(link, now, mode?.kind === 'scanner' ? mode.connection.name : '', mode?.kind === 'demo', finished);
  const recording = now.status?.recording ?? null;
  const current = recording?.survey_id ?? null;
  const running = useRef<string | null>(null);

  const askNotifications = useCallback(async () => {
    if (Platform.OS === 'android' && Platform.Version >= 33) await PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS);
    setNotifications(await mayNotify());
  }, []);

  const change = useCallback((next: Mode) => {
    setMode(next);
    AsyncStorage.setItem('mode', JSON.stringify(next)).catch(() => {});
    setTab(next.kind === 'none' ? 'Settings' : 'Scanner');
    if (next.kind === 'scanner') askNotifications();
  }, [askNotifications]);

  useEffect(() => {
    (async () => {
      const [savedMode, savedWait, connection] = await Promise.all([AsyncStorage.getItem('mode'), AsyncStorage.getItem('lostAfter'), opened()])
        .catch(() => [null, null, null]);
      if (savedWait) setLostAfter(Number(savedWait));
      const [steps, last] = await Promise.all([AsyncStorage.getItem('workflow'), AsyncStorage.getItem('remembered')]).catch(() => [null, null]);
      setWorkflow(readWorkflow(steps));
      if (last) setRemembered(JSON.parse(last));
      if (connection) change({ kind: 'scanner', connection });
      else {
        const saved: Mode = savedMode ? JSON.parse(savedMode) : { kind: 'none' };
        setMode(saved);
        if (saved.kind === 'none') setTab('Settings');
      }
      setNotifications(await mayNotify());
    })();
    const end = onOpened((connection) => change({ kind: 'scanner', connection }));
    const active = AppState.addEventListener('change', (state) => { if (state === 'active') mayNotify().then(setNotifications); });
    return () => { end(); active.remove(); };
  }, [change]);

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
  useEffect(() => { running.current = null; setFinished(null); setOpen(null); setTyped({}); }, [mode]);

  const store = (key: string, value: unknown) => { AsyncStorage.setItem(key, JSON.stringify(value)).catch(() => {}); };
  const onMode = (next: Mode) => {
    if (next.kind !== 'scanner') link?.stop(); // ends the background service
    change(next);
  };

  const critical = tab === 'Scanner' ? null : criticalLine(now.link, now.status);
  return (
    <SafeAreaProvider>
      <SafeAreaView style={a.screen}>
        <StatusBar style="light" />
        <KeyboardAvoidingView style={a.screen} behavior="padding">
          {critical && (
            <Pressable testID="critical" accessibilityRole="button" accessibilityLiveRegion="assertive" accessibilityLabel={`${critical}. Show details`}
              style={a.critical} onPress={() => setTab('Scanner')}>
              <Text style={a.criticalText}>{critical}</Text>
              <Text style={a.criticalMore}>Tap for details</Text>
            </Pressable>
          )}
          <OdometryBanner />
          {tab === 'View' ? <LiveScreen possible={mode?.kind === 'scanner'} online={now.link === 'online'} book={book} kinds={workflow.marks}
            recording={recording && current ? { page: book.running(current), at: () => recording.elapsed_s + Math.max(0, (Date.now() - seenAt) / 1000) } : null}
            onMark={(id, mark) => current && book.mark(now.link === 'online' ? link : null, book.running(current), id, mark)} mapSince={mapSince} onNewMap={() => setMapSince(Date.now())} /> : <ScrollView contentContainerStyle={a.body} keyboardShouldPersistTaps="handled">
            {mode?.kind === 'demo' && tab === 'Scanner' && <Text style={a.demo}>DEMO</Text>}
            {tab === 'Scanner' && <MainScreen link={link} now={now} seenAt={seenAt} book={book} workflow={workflow} remembered={remembered}
              onRemember={(r) => { setRemembered(r); if (mode?.kind === 'scanner') store('remembered', r); }} drafts={drafts} checking={checking} finished={finished} onFinished={setFinished} onDetails={(key) => { setOpen(key); setTab('Surveys'); }} />}
            {tab === 'Surveys' && <SurveysScreen book={book} link={link} online={now.link === 'online'} refresh={refresh} drafts={drafts} open={open} onOpen={setOpen} />}
            {tab === 'Settings' && mode && (
              <SettingsScreen mode={mode} onMode={onMode} lostAfter={lostAfter} notifications={notifications} onNotifications={askNotifications}
                workflow={workflow} onWorkflow={(w) => { setWorkflow(w); store('workflow', w); }}
                onLostAfter={(w) => { setLostAfter(w); AsyncStorage.setItem('lostAfter', String(w)).catch(() => {}); }} />
            )}
          </ScrollView>}
        </KeyboardAvoidingView>
        <View style={a.tabs} accessibilityRole="tablist">
          {TABS.map((t) => (
            <Pressable key={t} testID={`tab-${t}`} accessibilityRole="tab" accessibilityLabel={t} accessibilityState={{ selected: tab === t }} aria-selected={tab === t} style={a.tab} onPress={() => setTab(t)}>
              <Text style={[a.tabText, tab === t && a.selected]}>{t}</Text>
            </Pressable>
          ))}
        </View>
      </SafeAreaView>
    </SafeAreaProvider>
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
  tabText: { color: color.dim, fontSize: 16 },
  selected: { color: color.key, fontWeight: '700' },
});
