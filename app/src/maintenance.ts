// Statistics and logs of the scanner: what is asked, and how it is said. No React here, so it can be checked directly.
import { alertTitle, duration, type Info, minutes, type Schemas, size, type Status, type Survey } from './view.ts';
import type { Buzzer } from './buzzer.ts';
import type { MapMethod, Method } from './mapMethod.ts';
import type { RecordingCheck, Telemetry, TelemetryMode } from './recordingCheck.ts';

export type Statistics = Schemas['Statistics'];
export type Switches = Schemas['Switches'];
export type Log = Schemas['Log'];
export type LogPart = Schemas['LogPart'];
export type LogStarts = Schemas['LogStarts'];
export type LogStart = LogStarts['starts'][number];
export type LidarEvent = Schemas['LidarEvent'];
export type LidarEvents = Schemas['LidarEvents'];

/** Everything here is read only when it is called, and the scanner keeps nothing of it. */
export interface Maintenance {
  switches(): Promise<Switches>;
  /** For every phone, until somebody changes it again. */
  allow(what: keyof Switches, on: boolean): Promise<Switches>;
  statistics(): Promise<Statistics>;
  starts(): Promise<LogStarts>;
  log(part: LogPart, start: number, warningsOnly: boolean): Promise<Log>;
  lidarEvents(start: number): Promise<LidarEvents>;
  /** How far the check of a recording is, or what it found. It goes on only while it is asked again. again: not what it found before */
  check(survey: string, again?: boolean): Promise<RecordingCheck>;
  telemetry(): Promise<Telemetry>;
  /** For every phone */
  setTelemetry(mode: TelemetryMode): Promise<Telemetry>;
  buzzer(): Promise<Buzzer>;
  /** For every phone, at once. The scanner beeps twice with it */
  setBuzzer(change: Partial<Buzzer>): Promise<Buzzer>;
  mapMethod(): Promise<MapMethod>;
  /** For every phone. The map begins again within a few seconds */
  setMapMethod(method: Method): Promise<MapMethod>;
  /** The newest status file that the recorder wrote beside a recording, without places. null: there is none */
  newestStatusFile(): Promise<{ path: string; content: unknown } | null>;
}

type Ask = <T>(method: string, path: string, body?: unknown) => Promise<T>;

export const maintenance = (ask: Ask): Maintenance => ({
  switches: () => ask('GET', '/v1/switches'),
  allow: (what, on) => ask('PUT', '/v1/switches', { [what]: on }),
  statistics: () => ask('GET', '/v1/statistics'),
  starts: () => ask('GET', '/v1/logs/starts'),
  log: (part, start, warningsOnly) => ask('GET', `/v1/logs?part=${part}&start=${start}&level=${warningsOnly ? 'warnings' : 'all'}`),
  lidarEvents: (start) => ask('GET', `/v1/logs/lidar?start=${start}`),
  check: (survey, again) => ask('GET', `/v1/surveys/${encodeURIComponent(survey)}/check${again ? '?again=true' : ''}`),
  telemetry: () => ask('GET', '/v1/telemetry'),
  setTelemetry: (mode) => ask('PUT', '/v1/telemetry', { mode }),
  buzzer: () => ask('GET', '/v1/buzzer'),
  setBuzzer: (change) => ask('PUT', '/v1/buzzer', change),
  mapMethod: () => ask('GET', '/v1/map-method'),
  setMapMethod: (method) => ask('PUT', '/v1/map-method', { method }),
  async newestStatusFile() {
    const { surveys } = await ask<{ surveys: Survey[] }>('GET', '/v1/surveys');
    const newest = surveys.find((x) => !x.active);
    if (!newest) return null;
    const survey = `/v1/surveys/${encodeURIComponent(newest.id)}/files`;
    const { files } = await ask<Schemas['FileList']>('GET', survey);
    const path = files.map((f) => f.path).filter((p) => /(^|\/)status\d+\.json$/.test(p)).sort().pop();
    if (!path) return null;
    return { path, content: withoutPlaces(await ask('GET', `${survey}/${path.split('/').map(encodeURIComponent).join('/')}`)) };
  },
});

/** The status files have the position from the GNSS receiver in them. */
export function withoutPlaces(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(withoutPlaces);
  if (!value || typeof value !== 'object') return value;
  return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, /gnss|gps|gga|nmea|latitude|longitude/i.test(k) ? '(removed)' : withoutPlaces(v)]));
}

// --- statistics --------------------------------------------------------------------------------------------------------

export type Line = { name: string; value: string; bad?: boolean };
export type Group = { title: string; note?: string; lines: Line[] };

export const SERVICES: Record<Statistics['services'][number]['name'], string> = { recorder: 'Recorder', phone: 'Phone service', live: 'Live view and map', time: 'Time for the lidar' };

type Extra = NonNullable<Statistics['extras']>[number];
export const EXTRAS: Record<Extra['name'], string> = {
  gnss: 'GNSS receiver', camera0: 'Camera', camera1: 'Second camera', picamera: 'Camera (picamera)', 'picamera-ftp': 'Camera settings over FTP', thermal: 'Thermal camera',
  murata: 'Extra motion sensor', display: 'Display', 'fake-pps': 'Time signal for the lidar', 'slave-pps': 'Time from GNSS',
};
const FOR_TIME = ['fake-pps', 'slave-pps'];  // mandeye-remote does not switch these
function extrasNote(extras: Extra[]) {
  const time = extras.some((e) => FOR_TIME.includes(e.name)), others = extras.some((e) => !FOR_TIME.includes(e.name));
  return ['They start again and again, mostly because their hardware is not there.',
    others && 'The recording works without cameras, displays and receivers. To switch one off, on the scanner itself: sudo mandeye-remote extras.',
    time && 'The time services can give the lidar its time, so they are not switched off that way.'].filter(Boolean).join(' ');
}
const REASONS = { no_camera: 'no camera found', no_device: 'device not found' };

const NONE = '–';
const say = (n: number | null | undefined, unit: string, digits = 0) => (n == null ? NONE : `${n.toFixed(digits)}${unit}`);
const of = (n: number | null, all: number | null, show: (n: number) => string) => (n == null ? NONE : all == null ? show(n) : `${show(n)} of ${show(all)}`);

/** What cannot be read is shown as a dash, never as good. */
export function groups(x: Statistics, rest: Status['lidar_rest'] = null): Group[] {
  const { cpu, memory, stick, internal, wifi, clock } = x;
  const signal = wifi?.signal_dbm;
  const apart = clock.lidar_ms;
  const unset = apart != null && apart > 3600_000;
  return [
    ...x.lidars.map((l): Group => {
      const flow = (now: number | null, normal: number | null): string => (rest && !now ? (rest === 'resting' ? 'rests' : 'wakes up') : now == null ? NONE : `${Math.round(now)}${normal ? ` of ${normal}` : ''} packets/s`);
      const few = (now: number | null, normal: number | null) => !rest && now != null && (now === 0 || (normal != null && now < normal * 0.95));
      return { title: `Lidar ${l.model ?? ''} ${l.serial}`.replace(/ +/g, ' '), lines: [
        { name: 'Points', value: flow(l.points_per_s, l.points_normal), bad: few(l.points_per_s, l.points_normal) },
        { name: 'Motion data', value: flow(l.imu_per_s, l.imu_normal), bad: few(l.imu_per_s, l.imu_normal) },
        { name: 'Temperature', value: say(l.temp_c, ' °C') },
        { name: 'It reports', value: l.faults ? l.faults.map((f) => `${f.text ?? 'Unknown fault'} (${f.id})`).join('; ') || 'nothing' : NONE, bad: l.faults?.some((f) => f.level !== 'info') },
      ] };
    }),
    { title: 'Clocks', lines: [
      { name: 'Lidar and scanner', value: apart == null ? NONE : unset ? 'lidar not set by the scanner' : `${apart.toFixed(1)} ms apart`, bad: unset || (apart != null && apart > 50) },
      { name: 'Network port', value: clock.network_ns == null ? NONE : `${Math.abs(clock.network_ns) < 10_000 ? `${clock.network_ns} ns` : `${(clock.network_ns / 1e6).toFixed(2)} ms`} off${clock.network_steady ? '' : ', not steady'}`, bad: clock.network_steady === false },
      { name: 'Its correction', value: clock.network_ppb == null ? NONE : `${(clock.network_ppb / 1000).toFixed(1)} ppm` },
    ] },
    { title: 'USB stick', lines: [
      { name: 'Written', value: say(stick.write_mb_per_s, ' MB/s', 1) }, { name: 'Read', value: say(stick.read_mb_per_s, ' MB/s', 1) },
      { name: 'Busy', value: say(stick.busy, ' % of the time'), bad: (stick.busy ?? 0) >= 90 }, { name: 'Free', value: of(stick.free_bytes, stick.total_bytes, size) },
    ] },
    { title: 'Computer', lines: [
      { name: 'Load', value: say(cpu.load, ' %'), bad: (cpu.load ?? 0) >= 90 },
      { name: 'Each core', value: cpu.cores.length ? `${cpu.cores.map((c) => (c == null ? NONE : Math.round(c))).join(' · ')} %` : NONE },
      { name: 'Clock speed', value: of(cpu.mhz, cpu.most_mhz, String) + (cpu.mhz == null ? '' : ' MHz') },
      { name: 'Temperature', value: say(cpu.temp_c, ' °C'), bad: (cpu.temp_c ?? 0) >= 80 },
      { name: 'Fan', value: say(cpu.fan_rpm, ' turns/min') },
      { name: 'Free memory', value: of(memory.available_mb, memory.total_mb, String) + (memory.available_mb == null ? '' : ' MB'), bad: memory.available_mb != null && !!memory.total_mb && memory.available_mb < memory.total_mb * 0.1 },
      { name: 'Moved out of memory', value: say(memory.swap_used_mb, ' MB') },
      { name: 'Free on its own disk', value: of(internal.free_bytes, internal.total_bytes, size), bad: internal.free_bytes != null && internal.free_bytes < 5e8 },
    ] },
    { title: 'Programs of the scanner', note: 'Percent of one core, memory, running since, restarts by itself', lines: x.services.map((p) => ({
      name: SERVICES[p.name] ?? p.name, bad: p.running === false || !!p.restarts,
      value: p.running === false ? 'does not run' : p.running == null && p.cpu == null && p.memory_mb == null ? NONE : `${say(p.cpu, ' %')} · ${say(p.memory_mb, ' MB')} · ${duration(p.running_s)}${p.restarts == null ? ` · ${NONE}` : p.restarts ? ` · ${p.restarts} restart${p.restarts === 1 ? '' : 's'}` : ''}`,
    })) },
    ...(x.extras?.length ? [{ title: 'Extra services that fail', note: extrasNote(x.extras), lines: x.extras.map((e) => ({
      name: EXTRAS[e.name] ?? e.name, bad: true, value: `${e.reason ? REASONS[e.reason] ?? 'fails' : 'fails'} · ${e.restarts} restart${e.restarts === 1 ? '' : 's'}`,
    })) }] : []),
    { title: 'Other programs that use most', lines: x.processes.map((p) => ({ name: p.name, value: `${say(p.cpu, ' %')} · ${say(p.memory_mb, ' MB')}` })) },
    { title: 'WiFi to this phone', note: wifi ? undefined : 'Not known: this phone is not in the scanner\'s own WiFi, or its adapter does not tell.', lines: wifi ? [
      { name: 'Signal', value: signal == null ? NONE : `${signal} dBm, ${signal >= -60 ? 'good' : signal >= -72 ? 'fair' : 'weak'}`, bad: signal != null && signal < -72 },
      { name: 'To the phone', value: say(wifi.send_mbit, ' Mbit/s') }, { name: 'From the phone', value: say(wifi.receive_mbit, ' Mbit/s') },
      { name: 'Lost since it joined', value: wifi.failed == null ? NONE : `${wifi.failed} packets` },
    ] : [] },
  ];
}

// --- logs --------------------------------------------------------------------------------------------------------------

export const PARTS: [LogPart, string][] = [['recorder', 'Recorder'], ['phone', 'Phone service'], ['live', 'Live view'], ['wifi', 'WiFi'], ['time', 'Time service'], ['kernel', 'System']];
export const SHOWN_LINES = 300;
const SHARED = 100_000; // more than that does not fit through Android from app to app

/** "2026-12-30 18:04:05", always by the scanner's clock, as in the log itself */
export const clockTime = (at: string) => at.slice(0, 19).replace('T', ' ');

export function startName(s: LogStart): string {
  const which = s.start === 0 ? 'This start' : `${-s.start} before`;
  return `${which}: ${clockTime(s.first_at).slice(0, 16)}, ${duration((Date.parse(s.last_at) - Date.parse(s.first_at)) / 1000)} long`;
}

export const eventLine = (e: LidarEvent) => `${clockTime(e.at)}  ${e.level === 'critical' ? '!! ' : e.level === 'warning' ? '! ' : ''}${e.text}${e.times > 1 ? ` (${e.times} times until ${clockTime(e.until ?? e.at).slice(11)})` : ''}`;

/** What to know about a text that is not the whole log. */
export const missing = (x: { cut: boolean; limited: boolean }): string | null =>
  x.limited ? 'Something is being recorded, so only the newest lines were looked at.' : x.cut ? 'There is more in the log. These are the newest lines.' : null;

/** For another app: the end is what matters. */
export function toShare(text: string): string {
  if (text.length <= SHARED) return text;
  const end = text.slice(-SHARED);
  return `(Only the end. "Save as a file" gives everything.)\n${end.slice(end.indexOf('\n') + 1)}`;
}

/** The name of a file, by the phone's clock */
export function fileName(what: string, now: Date): string {
  const two = (n: number) => String(n).padStart(2, '0');
  return `Scanner ${what} ${now.getFullYear()}-${two(now.getMonth() + 1)}-${two(now.getDate())} ${two(now.getHours())}${two(now.getMinutes())}${two(now.getSeconds())}`;
}

// --- everything in one text --------------------------------------------------------------------------------------------

/**
 * One question after the other, because the scanner reads only one log at a time. What fails is named in the text.
 * @param goOn asked before every step; false ends it
 */
export async function report(scanner: Maintenance, about: { name: string; app: string; phone: string; info: Info | null; status: Status | null; now: Date }, progress: (done: number, all: number) => void, goOn: () => boolean = () => true): Promise<string | null> {
  const out: string[] = [];
  const { info, status } = about;
  const add = (title: string, text: string) => out.push(`${'='.repeat(80)}\n${title}\n${'='.repeat(80)}\n${text || '(nothing)'}\n`);
  const json = (x: unknown) => JSON.stringify(x, null, 2);
  const starts = [0, -1];
  const steps: [string, () => Promise<string>][] = [
    ['Statistics', async () => groups(await scanner.statistics(), status?.lidar_rest).map((g) => [g.title, ...g.lines.map((l) => `  ${l.name}: ${l.value}`)].join('\n')).join('\n')],
    ['Newest status file of the recorder', async () => { const f = await scanner.newestStatusFile(); return f ? `${f.path}\n${json(f.content)}` : ''; }],
    ['Starts of the scanner', async () => (await scanner.starts()).starts.map(startName).join('\n')],
    ...starts.flatMap((start): [string, () => Promise<string>][] => {
      const when = start ? 'the start before' : 'this start';
      return [
        [`Lidar events, ${when}`, async () => { const x = await scanner.lidarEvents(start); return [missing(x), ...x.events.map(eventLine)].filter(Boolean).join('\n'); }],
        ...PARTS.map(([part, name]): [string, () => Promise<string>] => [`Log: ${name}, ${when}`, async () => { const x = await scanner.log(part, start, false); return [missing(x), x.text].filter(Boolean).join('\n'); }]),
      ];
    }),
  ];
  add(`Report about the scanner ${about.name}`, [
    `Made by the phone: ${about.now.toISOString()}`, `App: ${about.app}, ${about.phone}`,
    `Service on the scanner: ${info?.gateway_version ?? NONE}, interface ${info?.api ?? NONE}`,
    `Recorder: ${info?.controller.version ?? NONE} ${info?.controller.hash ?? ''} ${info?.controller.hardware ?? ''}`.trim(),
    'Access codes, passwords and places are taken out. Times in the logs are those of the scanner\'s clock.'].join('\n'));
  add('Status', status ? [`${status.state}, ${status.alerts.map(alertTitle).join(', ') || 'no alerts'}, ${minutes(status.storage.minutes_left)} left`,
    json({ ...status, recording: status.recording && { ...status.recording, survey_name: undefined } })].join('\n') : '');
  for (const [i, [title, read]] of steps.entries()) {
    if (!goOn()) return null;
    progress(i, steps.length);
    add(title, await read().catch((e) => `Not available: ${e instanceof Error ? e.message : String(e)}`));
  }
  return goOn() ? out.join('\n') : null;
}
