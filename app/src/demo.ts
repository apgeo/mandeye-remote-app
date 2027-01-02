// A scanner that exists only in the app, to try it without hardware.
import { demoMaintenance } from './demoMaintenance.ts';
import type { ScannerLink, Snapshot, SurveyList } from './link.ts';
import { below, type StickEntry, type StickFile, type StickFolder } from './stick.ts';
import type { Command, CommandResult, Details, Info, LinkState, Media, NewMark, State, Status, Survey } from './view.ts';

const STILL_S = 35;

export class DemoScanner implements ScannerLink {
  private state: State = 'idle';
  private since = Date.now();
  private offAt = 0;
  private list: Survey[] = [];
  private listeners = new Set<(s: Snapshot) => void>();
  private timer: ReturnType<typeof setInterval> | null = null;

  watch(listener: (s: Snapshot) => void) {
    this.listeners.add(listener);
    this.timer ??= setInterval(() => this.tick(), 1000);
    listener({ link: this.link(), status: this.status() });
    return () => {
      this.listeners.delete(listener);
      if (!this.listeners.size) this.stop();
    };
  }

  stop() {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }

  private age = () => (Date.now() - this.since) / 1000;

  private go(state: State) {
    this.state = state;
    if (state !== 'saving' && state !== 'still_recording') this.since = Date.now();
    this.tell();
  }

  private tell() {
    const s: Snapshot = { link: this.link(), status: this.status() };
    this.listeners.forEach((l) => l(s));
  }

  private tick() {
    const active = this.list.find((s) => s.active);
    if (this.state === 'still_countdown' && this.age() >= 5) this.go('still_recording');
    else if (this.state === 'still_recording' && this.age() >= STILL_S) this.finish();
    if (active) active.files = this.state === 'recording' ? Math.floor(this.age() / 5) : active.files;
    this.tell();
  }

  private finish() {
    const active = this.list.find((s) => s.active);
    if (active) {
      Object.assign(active, { active: false, ended_at: new Date().toISOString(), duration_s: Math.round(this.age()), files: (active.files ?? 0) + 1 });
      active.bytes = (active.files ?? 0) * 2_200_000;
    }
    this.go('saving');
    setTimeout(() => this.go('idle'), 2000);
  }

  status(): Status {
    const active = this.list.find((s) => s.active);
    const still = active?.kind === 'still';
    return {
      state: this.state, health: 'ok', alerts: [], safe_to_power_off: this.state === 'idle', limited: false,
      recording: active ? {
        kind: active.kind, elapsed_s: this.age(), remaining_s: still ? Math.max(0, STILL_S - this.age()) : null, survey_id: active.id,
        survey_name: active.name, files: active.files ?? 0, points: (active.files ?? 0) * 500_000, last_file_age_s: this.age() % 5,
      } : null,
      storage: { writable: true, free_bytes: 48e9, total_bytes: 64e9, minutes_left: 1700 },
      lidars: [{ serial: 'DEMO', model: 'Mid-360L', points_ok: true, imu_ok: true, point_packets_per_s: 1041, imu_packets_per_s: 200 }],
      system: { cpu_temp_c: 41, mem_available_mb: 3560, mem_total_mb: 4045, under_voltage: false, throttled: false, time: new Date().toISOString() },
    };
  }

  async command(command: Command, details: Details = {}): Promise<CommandResult> {
    const refuse = (reason: 'not_idle' | 'not_recording', message: string): CommandResult => ({ result: 'rejected', state: this.state, reason, message });
    if (command === 'stop') {
      if (this.state !== 'recording') return refuse('not_recording', 'No continuous recording is running.');
      this.finish();
    } else {
      if (this.state !== 'idle') return refuse('not_idle', 'A recording is already running.');
      const kind = command === 'still' ? 'still' : 'continuous';
      this.list.unshift({ id: String(Date.now()), name: null, project: null, team: null, note: null, ...clean(details), marks: [], problems: [], notes_files: [], watched: 'full',
        empty_files: 0, missing_files: 0, kind, started_at: new Date().toISOString(), ended_at: null, active: true,
        interrupted: false, files: 0, bytes: 0, segments: [] });
      this.go(command === 'still' ? 'still_countdown' : 'recording');
    }
    return { result: 'accepted', state: this.state, reason: null, message: null };
  }

  /** Two seconds after switching off it is silent, and after a minute somebody has switched it on again. */
  private link = (): LinkState => (Date.now() - this.offAt > 2000 && Date.now() - this.offAt < 60_000 ? 'lost' : 'online');

  async info(): Promise<Info> {
    return { api: 'demo', gateway_version: 'demo', demo: true, controller: { version: null }, features: [], can: ['media', 'power-off', 'statistics', 'logs', 'check', 'telemetry', 'map-method', 'files', 'buzzer'] };
  }

  maintenance = demoMaintenance(() => this.status());

  async stickFolder(path: string, from: number): Promise<StickFolder> {
    const found = new Map<string, StickEntry>();
    for (const [name, text] of Object.entries(FILES)) {
      if (path && !name.startsWith(`${path}/`)) continue;
      const [first, ...rest] = name.slice(path ? path.length + 1 : 0).split('/');
      found.set(first, { name: first, kind: rest.length ? 'folder' : 'file', bytes: rest.length ? null : text?.length ?? 1_840_000, changed_at: '2026-12-29T10:00:00Z' });
    }
    const entries = [...found.values()].sort((a, b) => Number(a.kind !== 'folder') - Number(b.kind !== 'folder') || a.name.localeCompare(b.name));
    return { path, count: entries.length, from, entries: entries.slice(from) };
  }

  async stickFile(path: string): Promise<StickFile> {
    const text = FILES[path];
    if (text == null) throw new Error('There is no such file.');
    return { path, bytes: text.length, kind: 'text', text, picture: null, complete: true };
  }

  async wake(): Promise<CommandResult> {
    return { result: 'accepted', state: this.state, reason: null, message: null };
  }

  async powerOff(): Promise<CommandResult> {
    if (this.state !== 'idle') return { result: 'rejected', state: this.state, reason: 'not_idle', message: 'The scanner is still recording or saving. Stop first.' };
    this.offAt = Date.now();
    return { result: 'accepted', state: this.state, reason: null, message: null };
  }

  async surveys(): Promise<SurveyList> {
    return { available: true, writable: true, surveys: this.list.map((s) => ({ ...s })) };
  }

  private find(id: string): Survey {
    const survey = this.list.find((s) => s.id === id);
    if (!survey) throw new Error('There is no such survey.');
    return survey;
  }

  async describe(id: string, details: Details): Promise<Survey> {
    return { ...Object.assign(this.find(id), clean(details)) };
  }

  async mark(id: string, mark: string, m: NewMark): Promise<Survey> {
    const survey = this.find(id);
    const made = { text: null, at_s: null, phone_time: null, place: null, ...m, id: mark, folder: null, file: null, media: survey.marks.find((x) => x.id === mark)?.media ?? [] };
    survey.marks = [...survey.marks.filter((x) => x.id !== mark), made].sort((a, b) => (a.at_s ?? 0) - (b.at_s ?? 0));
    return { ...survey };
  }

  private media(id: string, mark: string, name: string, more: Media[]): Survey {
    const survey = this.find(id);
    survey.marks = survey.marks.map((m) => (m.id === mark ? { ...m, media: [...(m.media ?? []).filter((x) => x.name !== name), ...more] } : m));
    return { ...survey };
  }

  async attach(id: string, mark: string, name: string): Promise<Survey> {
    return this.media(id, mark, name, [{ name, type: name.endsWith('.jpg') ? 'picture' : 'voice', path: `notes/${name}`, bytes: 0 }]);
  }

  async detach(id: string, mark: string, name: string): Promise<Survey> {
    return this.media(id, mark, name, []);
  }

  async unmark(id: string, mark: string): Promise<Survey> {
    const survey = this.find(id);
    survey.marks = survey.marks.filter((x) => x.id !== mark);
    return { ...survey };
  }
}

/** An invented stick. null: a recording, which cannot be shown */
const FILES: Record<string, string | null> = {
  ...Object.fromEntries([0, 1, 2].flatMap((n) => [[below('continousScanning_0000', `lidar000${n}.laz`), null], [below('continousScanning_0000', `imu000${n}.csv`), 'timestamp gyroX gyroY gyroZ accX accY accZ\n0.005 0.01 0.00 -0.01 0.02 0.01 1.00\n']])),
  'notes/Entrance_0000_0.txt': 'Entrance\nProject: Demo cave\n\nMarks\n0:42  Junction: low passage on the left\n',
  'version.txt': 'demo\n',
};

const clean = (details: Details) => Object.fromEntries(Object.entries(details).map(([k, v]) => [k, v?.trim() || null]));
