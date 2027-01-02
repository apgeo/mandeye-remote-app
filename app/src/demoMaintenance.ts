// Invented statistics and logs, for the scanner that exists only in the app.
import type { Buzzer } from './buzzer.ts';
import { Refused } from './calls.ts';
import type { LidarEvent, Maintenance, Statistics, Switches } from './maintenance.ts';
import type { MapMethod } from './mapMethod.ts';
import type { RecordingCheck, Telemetry } from './recordingCheck.ts';
import type { Status } from './view.ts';

export function demoMaintenance(status: () => Status): Maintenance {
  const allowed: Switches = { statistics: 'on', logs: 'on' };
  const begun = Date.now() - 1800_000;
  const at = (s: number, start = 0) => new Date(begun + s * 1000 + start * 86400_000).toISOString();
  const wave = (middle: number, by: number, every: number) => middle + by * Math.sin(Date.now() / 1000 / every);
  const event = (s: number, kind: LidarEvent['kind'], level: LidarEvent['level'], text: string, times = 1): LidarEvent => ({ at: at(s), until: times > 1 ? at(s + times) : null, times, kind, level, text });
  const check = (what: keyof Switches) => { if (allowed[what] !== 'on') throw new Error('This is switched off on the scanner.'); };
  const telemetry: Telemetry = { mode: 'off', writing: false, stopped: null, files: 2, bytes: 840_000, most_bytes: 50e6 };
  const map: MapMethod = { method: 'hdmapping', methods: ['hdmapping', 'rko'] };
  let beeps: Buzzer = { enabled: true, volume: 100, interval_s: 0 };
  let asked = 0;
  return {
    async check(): Promise<RecordingCheck> {
      if (status().recording) throw new Refused(409, 'A recording is checked only while nothing is being recorded.');
      asked = (asked + 1) % 3;
      if (asked) return { state: 'running', share: asked / 3 };
      return { state: 'done', share: 1, verdict: 'good', text: 'Good: complete, and the lidar sent everything.', reasons: [
        { level: 'note', code: 'save_slow', text: 'The USB stick was slow once, up to 4.3 s. Nothing was lost by it. At 0:00:10, file 0002.', at_s: 10, file: 2 }],
      values: { files: 12, duration_s: 60, points: 6_000_000, points_percent: 100, motion_percent: 100, between_files_s: 5, save_s: 4.3, clocks_ppm: 44, clocks_apart_ms: 5, cpu_temp_c: 52, lidar_temp_c: 48, memory_mb: 3560 } };
    },
    telemetry: async () => ({ ...telemetry, writing: telemetry.mode !== 'off' && !!status().recording }),
    async setTelemetry(mode) {
      return { ...telemetry, mode: telemetry.mode = mode };
    },
    buzzer: async () => beeps,
    setBuzzer: async (change) => (beeps = { ...beeps, ...change }),
    mapMethod: async () => ({ ...map }),
    async setMapMethod(method) {
      return { ...map, method: map.method = method };
    },
    switches: async () => ({ ...allowed }),
    async allow(what, on) {
      allowed[what] = on ? 'on' : 'off';
      return { ...allowed };
    },
    async statistics(): Promise<Statistics> {
      check('statistics');
      const recording = !!status().recording;
      const cores = [wave(recording ? 45 : 12, 8, 3), wave(9, 4, 5), wave(6, 3, 7), wave(4, 2, 4)];
      return {
        seconds: 2,
        cpu: { load: cores.reduce((a, b) => a + b) / 4, cores, mhz: recording ? 2400 : 1500, most_mhz: 2400, temp_c: wave(52, 1, 20), fan_rpm: 2800 },
        memory: { total_mb: 4045, available_mb: 3560, swap_used_mb: 0 },
        stick: { read_mb_per_s: 0, write_mb_per_s: recording ? wave(0.5, 0.2, 3) : 0, busy: recording ? wave(6, 3, 3) : 0, free_bytes: 48e9, total_bytes: 64e9 },
        internal: { free_bytes: 19e9, total_bytes: 31e9 },
        services: [
          { name: 'recorder', running: true, cpu: recording ? wave(38, 6, 3) : 14, memory_mb: recording ? 180 : 95, running_s: (Date.now() - begun) / 1000 - 35, restarts: 0 },
          { name: 'phone', running: true, cpu: 2.1, memory_mb: 41, running_s: (Date.now() - begun) / 1000 - 8, restarts: 0 },
          { name: 'live', running: true, cpu: 0, memory_mb: 33, running_s: (Date.now() - begun) / 1000 - 8, restarts: 0 },
          { name: 'time', running: true, cpu: 0.2, memory_mb: 5, running_s: (Date.now() - begun) / 1000 - 12, restarts: 0 }],
        processes: [['hostapd', 0.4, 6], ['kworker/0:2', 0.3, 0], ['systemd-journald', 0.2, 18], ['NetworkManager', 0.1, 21], ['systemd', 0, 12]].map(([name, cpu, memory_mb]) => ({ name, cpu, memory_mb }) as Statistics['processes'][number]),
        wifi: { signal_dbm: Math.round(wave(-51, 4, 6)), send_mbit: 433.3, receive_mbit: 390, failed: 3 },
        lidars: [{ serial: 'DEMO', model: 'Mid-360L', points_per_s: 1041, points_normal: 1041, imu_per_s: 200, imu_normal: 200, temp_c: 48, faults: [] }],
        clock: { lidar_ms: 0.4, network_ns: Math.round(wave(0, 40, 2)), network_ppb: 47012, network_steady: true },
      };
    },
    starts: async () => ({ limited: false, starts: [0, -1, -2].map((start) => ({ start, first_at: at(0, start), last_at: at(1800, start) })) }),
    async log(part, start, warningsOnly) {
      check('logs');
      const lines = ([[4, 'program: /opt/mandeye/control_program 0.82 mandeye-direct-cm5.h'], [9, ' **** Adding lidar DEMO handle 1'], [40, 'Lidar did not answer in time (invented)'], [100, 'State transtion from WAIT_FOR_RESOURCES to IDLE']] as const)
        .filter(([, text]) => part === 'recorder' && (!warningsOnly || text.includes('did not')));
      return { part, start, lines: lines.length, cut: false, limited: false, text: lines.map(([s, text]) => `${at(s, start).slice(0, 19).replace('T', ' ')} control_program: ${text}`).join('\n') };
    },
    async lidarEvents(start) {
      check('logs');
      return { start, cut: false, limited: false, events: [
        event(3, 'link', 'info', 'Cable: signal, 100Mbps'), event(35, 'restart', 'info', 'The recording program 0.82 started'), event(38, 'found', 'info', 'Found: DEMO'),
        event(39, 'clock', 'info', 'Its clock is not set yet', 60), event(200, 'recording', 'info', 'Recording started'), event(420, 'fault', 'warning', 'Alert: The lidar reports that its window is dirty or covered. [0104]'),
        event(600, 'recording', 'info', 'Recording ended'), event(900, 'rest', 'info', 'Goes to rest, 300 s without a recording')] };
    },
    newestStatusFile: async () => null,
  };
}
