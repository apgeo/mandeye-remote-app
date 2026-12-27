import AsyncStorage from '@react-native-async-storage/async-storage';
import { StatusBar } from 'expo-status-bar';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, SafeAreaView, ScrollView, StyleSheet, Text, TextInput, View } from 'react-native';
import { Command, readStatus, sendCommand, Status } from './src/scanner';

// 10.0.2.2 is this computer as seen from the Android emulator.
const DEFAULT_ADDRESS = 'http://10.0.2.2:8003';

export default function App() {
  const [address, setAddress] = useState(DEFAULT_ADDRESS);
  const [status, setStatus] = useState<Status | null>(null);
  const [online, setOnline] = useState(false);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [rate, setRate] = useState<number | null>(null);
  const previous = useRef<{ at: number; packets: number } | null>(null);

  useEffect(() => {
    AsyncStorage.getItem('address').then((saved) => saved && setAddress(saved)).catch(() => {});
  }, []);

  useEffect(() => {
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    previous.current = null;
    const poll = async () => {
      try {
        const next = await readStatus(address);
        if (stopped) return;
        const packets = next.lidar?.counters?.lidar;
        const now = Date.now();
        if (packets !== undefined) {
          const before = previous.current;
          if (before && packets >= before.packets) setRate(((packets - before.packets) * 1000) / (now - before.at));
          previous.current = { at: now, packets };
        } else setRate(null);
        setStatus(next);
        setOnline(true);
      } catch {
        if (!stopped) setOnline(false);
      }
      if (!stopped) timer = setTimeout(poll, 1000);
    };
    poll();
    return () => { stopped = true; clearTimeout(timer); };
  }, [address]);

  const run = useCallback(async (command: Command) => {
    setBusy(true);
    setMessage('');
    try {
      setStatus(await sendCommand(address, command));
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }, [address]);

  const idle = status?.state === 'IDLE' || status?.state === 'STOPPED';
  const last = status?.lastLazStatus;
  return (
    <SafeAreaView style={s.screen}>
      <StatusBar style="auto" />
      <ScrollView contentContainerStyle={s.body}>
        <Text style={s.title}>MANDEYE remote</Text>
        <TextInput
          testID="address" style={s.input} defaultValue={address} key={address}
          autoCapitalize="none" autoCorrect={false}
          onSubmitEditing={(e) => {
            const value = e.nativeEvent.text.trim().replace(/\/+$/, '');
            setAddress(value);
            AsyncStorage.setItem('address', value).catch(() => {});
          }}
        />
        <Text testID="state" style={[s.state, !online && s.bad]}>
          {online ? status?.state : status ? 'LINK LOST' : 'CONNECTING'}
        </Text>
        {!online && status && <Text style={s.bad}>A running recording continues on the scanner.</Text>}
        <View style={s.row}>
          <Button label="Start" disabled={!online || busy || !idle} onPress={() => run('start')} />
          <Button label="Stop" disabled={!online || busy || status?.state !== 'SCANNING'} onPress={() => run('stop')} />
          <Button label="Still scan" disabled={!online || busy || !idle} onPress={() => run('still')} />
        </View>
        {!!message && <Text testID="message" style={s.bad}>{message}</Text>}
        <Field name="Lidar" value={status?.lidar?.LivoxLidarInfo?.sn ?? status?.lidar_sdk} />
        <Field name="Lidar packets/s" value={rate === null ? undefined : rate.toFixed(0)} />
        <Field name="Last file" value={last?.filename ? last.filename.split('/').slice(-2).join('/') : undefined} />
        <Field name="Points in last file" value={last?.filename ? last.points_count?.toLocaleString() : undefined} />
        <Field name="CPU temperature" value={(status?.cpu_temp_c ?? -1) > 0 ? `${status!.cpu_temp_c!.toFixed(0)} °C` : undefined} />
        <Field name="Free memory" value={status?.mem_available_mb ? `${status.mem_available_mb} MB` : undefined} />
      </ScrollView>
    </SafeAreaView>
  );
}

function Button(p: { label: string; disabled: boolean; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={p.label} disabled={p.disabled} onPress={p.onPress}
      style={[s.button, p.disabled && s.disabled]}>
      <Text style={s.buttonText}>{p.label}</Text>
    </Pressable>
  );
}

function Field({ name, value }: { name: string; value?: string }) {
  return (
    <View style={s.field}><Text style={s.name}>{name}</Text><Text style={s.value}>{value ?? '—'}</Text></View>
  );
}

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#fff' },
  body: { padding: 20, paddingTop: 56, gap: 12 },
  title: { fontSize: 22, fontWeight: '600' },
  input: { borderWidth: 1, borderColor: '#aaa', borderRadius: 8, padding: 10, color: '#000' },
  state: { fontSize: 28, fontWeight: '700', color: '#0a6b2d' },
  bad: { color: '#b3261e' },
  row: { flexDirection: 'row', gap: 10 },
  button: { flex: 1, backgroundColor: '#1a56a8', borderRadius: 10, paddingVertical: 18, alignItems: 'center' },
  disabled: { opacity: 0.35 },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  field: { flexDirection: 'row', justifyContent: 'space-between', gap: 12 },
  name: { color: '#555' },
  value: { flexShrink: 1, textAlign: 'right' },
});
