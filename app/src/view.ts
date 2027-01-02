// What the main screen says for every link state, scanner state and alert. No React here, so it can be checked directly.
import type { components } from './api.ts';

export type Schemas = components['schemas'];
export type Status = Schemas['Status'];
export type State = Schemas['State'];
export type Alert = Schemas['Alert'];
export type Survey = Schemas['Survey'];
export type CommandResult = Schemas['CommandResult'];
export type Info = Schemas['Info'];
export type Details = Schemas['Details'];
export type Mark = Schemas['Mark'];
export type NewMark = Schemas['NewMark'];
export type Media = Schemas['Media'];
export type LinkState = 'off' | 'connecting' | 'waiting_wifi' | 'wifi_off' | 'wifi_refused' | 'vpn' | 'online' | 'lost' | 'unauthorized';
export type Command = 'start' | 'stop' | 'still';
export type Tone = 'good' | 'active' | 'warning' | 'bad' | 'quiet';

const STATE: Record<State, { title: string; tone: Tone; hint?: string }> = {
  starting: { title: 'Starting', tone: 'quiet', hint: 'The scanner is waiting for the lidar.' },
  idle: { title: 'Ready', tone: 'good' },
  waking: { title: 'Waking the lidar', tone: 'active', hint: 'The recording begins by itself in about 10 seconds. Please wait.' },
  recording: { title: 'Recording', tone: 'active' },
  saving: { title: 'Saving', tone: 'active', hint: 'Do not switch off yet.' },
  still_countdown: { title: 'Hold still', tone: 'active', hint: 'The still scan is about to begin.' },
  still_recording: { title: 'Still scan', tone: 'active', hint: 'Do not move the scanner.' },
  lidar_error: { title: 'Lidar error', tone: 'bad', hint: 'Check the lidar cable, then restart the scanner.' },
  storage_error: { title: 'Disk error', tone: 'bad', hint: 'Check the USB stick, then restart the scanner.' },
  offline: { title: 'No recording program', tone: 'bad', hint: 'The scanner is reachable, but its recording program does not answer.' },
};

const LINK: Record<Exclude<LinkState, 'online' | 'lost'>, { title: string; tone: Tone; hint: string }> = {
  off: { title: 'Not connected', tone: 'quiet', hint: 'Connect to a scanner in Settings.' },
  connecting: { title: 'Connecting', tone: 'quiet', hint: 'Looking for the scanner.' },
  waiting_wifi: { title: 'Joining WiFi', tone: 'quiet', hint: 'Allow the connection when Android asks.' },
  wifi_off: { title: 'WiFi is off', tone: 'bad', hint: 'Switch on the WiFi of this phone. The app then connects by itself.' },
  wifi_refused: { title: 'No scanner WiFi', tone: 'bad', hint: 'The WiFi was not found or not allowed. Go closer to the scanner and try again, or join it in the settings of this phone.' },
  vpn: { title: 'Blocked by a VPN', tone: 'bad', hint: 'A VPN on this phone, for example Tailscale, keeps this app from the WiFi of the scanner. Switch the VPN off, or exclude this app in its settings. The app then connects by itself. It may also help to join the WiFi of the scanner in the settings of this phone.' },
  unauthorized: { title: 'Access refused', tone: 'bad', hint: 'The access code has changed. Scan the QR code of the scanner again.' },
};

export const ALERT_TEXT: Record<Alert['code'], { text: string; advice: string }> = {
  save_failed: { text: 'Saving failed', advice: 'Data is being lost. Stop and check the USB stick.' },
  no_new_file: { text: 'No new files', advice: 'Nothing is being saved. Stop and check the USB stick.' },
  lidar_lost: { text: 'Lidar silent', advice: 'Check the lidar cable.' },
  lidar_no_power: { text: 'Lidar without power', advice: 'The battery is probably almost empty: charge or change it. If it is full, check the plug of the lidar.' },
  lidar_not_found: { text: 'Lidar not found', advice: 'Does it turn? Check the power supply first, then the plug of the lidar.' },
  lidar_dirty: { text: 'Lidar window dirty', advice: 'Clean it with a soft cloth. The lidar also says so when something is right in front of it.' },
  lidar_hot: { text: 'Lidar hot', advice: 'Let it cool down. It may switch itself off.' },
  lidar_voltage: { text: 'Lidar: wrong voltage', advice: 'The battery is probably almost empty: charge or change it.' },
  lidar_fault: { text: 'Lidar reports a fault', advice: 'Restart the scanner. If it comes back, note the number.' },
  imu_lost: { text: 'No motion data', advice: 'The recording cannot be used without it. Restart the scanner.' },
  storage_missing: { text: 'USB stick missing', advice: 'It is missing or cannot be written.' },
  storage_low: { text: 'Disk almost full', advice: 'Less than 15 minutes left.' },
  storage_very_low: { text: 'Disk full soon', advice: 'Less than 5 minutes left.' },
  storage_slow: { text: 'USB stick too slow', advice: 'Points may get lost. Use a faster stick next time.' },
  points_thinned: { text: 'Only a part of the points stored', advice: 'There were too many for one file. Usual after a still scan; in a recording the USB stick is too slow.' },
  under_voltage: { text: 'Low voltage', advice: 'Charge or change the battery.' },
  throttled: { text: 'Scanner slowed down', advice: 'It is too hot or short of power.' },
  hot: { text: 'Scanner hot', advice: 'Let it cool down.' },
  stopped_unexpectedly: { text: 'Recording ended by itself', advice: 'Check the scanner before you go on.' },
  controller_restarted: { text: 'Scanner restarted itself', advice: 'Check that it is recording.' },
  controller_offline: { text: 'Recording program silent', advice: 'Look at the scanner. Restart it if this stays.' },
  limited_status: { text: 'Few checks possible', advice: 'The scanner runs its original software.' },
};

export type View = { title: string; tone: Tone; hint: string | null; can: Record<Command, boolean>; stale: boolean };

/** Nothing may be switched off or copied in these. */
export const BUSY: State[] = ['waking', 'recording', 'saving', 'still_countdown', 'still_recording'];

const has = (status: Status, ...codes: Alert['code'][]) => status.alerts.some((a) => codes.includes(a.code));

/** The lidar goes off with a weak battery before the computer does. Without the voltage it could also be its plug. */
const powerTitle = (status: Status) =>
  has(status, 'lidar_voltage') || (has(status, 'under_voltage') && has(status, 'lidar_no_power', 'lidar_lost', 'lidar_not_found')) ? 'Battery too low' : has(status, 'lidar_no_power') ? 'Lidar without power' : null;

const REST = { resting: 'The lidar rests. A start wakes it, which takes about 10 seconds.', waking: 'The lidar is waking up.' };

/** With the numbers of the faults, or the lidar if there are several */
export function alertTitle(a: Alert): string {
  const more = [a.detail, a.lidar].filter(Boolean).join(', ');
  return (ALERT_TEXT[a.code]?.text ?? a.message) + (more ? ` (${more})` : '');
}

export function mainView(link: LinkState, status: Status | null, browser = false): View {
  const none = { start: false, stop: false, still: false };
  if (link === 'online' && status) {
    const s = STATE[status.state] ?? { title: status.state, tone: 'quiet' as Tone };
    const tone = status.health === 'critical' ? 'bad' : status.health === 'warning' ? 'warning' : s.tone;
    const idle = status.state === 'idle';
    const power = BUSY.includes(status.state) ? null : powerTitle(status);
    return { title: power ?? s.title, tone, hint: power ? 'Charge or change the battery.' : s.hint ?? (idle && status.lidar_rest ? REST[status.lidar_rest] : null), can: { start: idle, still: idle, stop: status.state === 'recording' }, stale: false };
  }
  if (link === 'lost' || (link !== 'off' && status)) {
    const busy = !!status && BUSY.includes(status.state);
    return { title: 'Link lost', tone: 'warning', can: none, stale: true,
      hint: (busy ? 'The recording continues on the scanner.' : 'Trying to reach the scanner again.')
        + (status && has(status, 'lidar_no_power', 'under_voltage') ? ' Its battery was low, so it may have gone off.' : '') + (link === 'wifi_off' ? ' The WiFi of this phone is off.' : link === 'vpn' ? ' A VPN on this phone may be in the way: switch it off, or exclude this app in its settings.' : '') };
  }
  const l = LINK[link === 'online' ? 'connecting' : (link as keyof typeof LINK)] ?? LINK.connecting;
  const hint = browser && link === 'unauthorized' ? 'The access code is wrong or has changed. Open the link of the scanner again, or enter the code in Settings.' : l.hint;
  return { ...l, hint, can: none, stale: false };
}

/**
 * After the scanner was told to switch off. Nobody can see from here that it is off, only that it is silent and that the usual time has passed.
 * @return null when it does not count any more, because the scanner answers again
 */
export function offView(seconds: number, link: LinkState, waitS: number): View | null {
  if (link === 'online' && seconds > 45) return null;
  const left = Math.ceil(waitS - seconds);
  const sure = left <= 0 && link !== 'online';
  return { title: sure ? 'Switched off' : 'Switching off', tone: sure ? 'good' : 'warning', can: { start: false, stop: false, still: false }, stale: false,
    hint: sure ? 'It is silent. You can cut the power when its lights are out.' : left > 0 ? `Do not cut the power yet. ${left} s` : 'Do not cut the power yet, it still answers.' };
}

/** Whether alerts of this scanner matter now. In its first seconds a recording has no details yet; an error may have come in the middle of one. */
export const isBusy = (status: Status | null): boolean => !!status && (!!status.recording || !['idle', 'starting', 'offline', 'lidar_error', 'storage_error'].includes(status.state));

/** For the tabs that do not list the alerts: the critical ones in one line. */
export function criticalLine(link: LinkState, status: Status | null): string | null {
  if (link !== 'online' || !status) return null;
  const texts = status.alerts.filter((a) => a.severity === 'critical').map((a) => ALERT_TEXT[a.code]?.text ?? a.message);
  return texts.length ? [...new Set(texts)].join(' · ') : null;
}

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return '–';
  const s = Math.max(0, Math.floor(seconds));
  const two = (n: number) => String(n).padStart(2, '0');
  return s >= 3600 ? `${Math.floor(s / 3600)}:${two(Math.floor((s % 3600) / 60))}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`;
}

export function size(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return '–';
  if (bytes >= 1e9) return `${(bytes / 1e9).toFixed(1)} GB`;
  return bytes >= 1e6 ? `${Math.round(bytes / 1e6)} MB` : `${Math.round(bytes / 1e3)} kB`;
}

export function minutes(value: number | null | undefined): string {
  if (value === null || value === undefined) return '–';
  return value >= 120 ? `${Math.floor(value / 60)} h` : `${Math.floor(value)} min`;
}

export function rejection(result: CommandResult): string | null {
  return result.result === 'accepted' ? null : result.message ?? 'The scanner refused the command.';
}

export type LiveInfo = {
  state: 'connecting' | 'live' | 'silent' | 'unavailable' | 'failed'; pictures: number; points: number; missed: number;
  tracking: 0 | 1 | 2 | 3; breaks: number; walked: number;
  map?: number; // which map it is, if the scanner tells: places of another one mean nothing here
  place?: number[]; // of the scanner in the map, in m
  loading?: number; // share of the map so far that has arrived; absent when it is complete
};

export function liveHint(info: LiveInfo, online: boolean, rest: Status['lidar_rest'] = null): string {
  if (online && rest && info.state !== 'live') return rest === 'waking' ? 'The lidar is waking up. This takes about 10 seconds.' : 'The lidar rests.';
  if (info.state === 'live') return `Live, ${info.pictures} pictures per second${info.missed ? ', with gaps' : ''}`;
  if (info.state === 'silent') return 'The lidar sends no points.';
  if (info.state === 'unavailable' && online) return 'This scanner does not offer the live view.';
  return 'Connecting';
}

/** The map is only a preview, so the text must not promise more. */
export function mapHint(info: LiveInfo, online: boolean, rest: Status['lidar_rest'] = null): { text: string; tone: Tone } {
  if (info.state === 'failed') return { text: 'This phone has stopped calculating the map. The recording is not affected. "New map" begins again.', tone: 'bad' };
  if (online && rest && (info.state !== 'live' || info.tracking === 0)) return { text: liveHint({ ...info, state: 'silent' }, online, rest), tone: 'quiet' };
  if (info.state !== 'live') {
    const text = info.state === 'silent' ? 'No data from the scanner.' : info.state === 'unavailable' && online ? 'This scanner does not offer the map.' : 'Connecting';
    return { text, tone: 'quiet' };
  }
  const broken = info.breaks ? ` Broken ${info.breaks === 1 ? 'once' : `${info.breaks} times`}: the parts may not fit together.` : '';
  if (info.loading !== undefined) return { text: `Loading the map: ${Math.floor(info.loading * 100)} %.`, tone: 'quiet' };
  if (info.tracking === 3) return { text: `Tracking lost. The recording is not affected.${broken}`, tone: 'bad' };
  if (info.tracking === 2) return { text: 'Poor view. Walk slowly, keep walls in sight.', tone: 'warning' };
  if (info.tracking === 0) return { text: 'Waiting for the lidar. Hold the scanner still for a moment.', tone: 'quiet' };
  return { text: `Following, ${Math.round(info.walked)} m walked.${broken}`, tone: broken ? 'warning' : 'good' };
}

/** How much there is around the map. bare: only the tabs and warnings. full: nothing but serious warnings */
export type Frame = 'all' | 'bare' | 'full';

/** The line above the map, or null. Without the other tabs in sight, a lost link has to be said here; an empty picture is always explained, except on the full screen. */
export function worthSaying(frame: Frame, hint: { text: string; tone: Tone }, state: LiveInfo['state'], online: boolean, recording: boolean): { text: string; tone: Tone } | null {
  if (frame === 'all') return hint;
  if (!online && recording) return { text: 'Link lost. The recording continues on the scanner.', tone: 'bad' };
  if (hint.tone === 'bad') return hint;
  return frame === 'bare' && (hint.tone === 'warning' || state !== 'live') ? hint : null;
}

/** Marks of this recording that the map cannot show, so that nobody looks for them. */
export const marksWithoutPlace = (n: number) => `${n} ${n === 1 ? 'mark is' : 'marks are'} not on this map. ${n === 1 ? 'It is' : 'They are'} kept in the list, with the time.`;
