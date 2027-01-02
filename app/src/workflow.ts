// The steps of a survey: checks before the start, name, marks, summary, notes. No React here, so it can be checked directly.
import { countText } from './attached.ts';
import type { Followed } from './odometryTypes.ts';
import { ALERT_TEXT, duration, type Mark, minutes, size, type Status, type Survey, type Tone } from './view.ts';

/** Everything here can be changed in the settings, because every cave and every team is different. */
export type Workflow = {
  checklist: boolean; // show the checks before the start
  minMinutes: number; // less recording time than this is pointed out
  maxClockS: number; // so much may the scanner's clock differ from the phone's
  suggestNames: boolean;
  summary: boolean; // show the summary after a recording
  check: boolean; // and let the scanner check the recording for it
  marks: string[]; // the buttons during a recording
  offS: number; // so long after switching off the power may be cut
  mapFromStart: boolean; // the scanner's map begins with the recording, not when it is first looked at
  copyWaitMin: number; // so long a copy waits for a scanner that does not answer
  pictureSide: number; // longest side of the pictures of marks, in pixels
};
export const WORKFLOW: Workflow = { checklist: true, minMinutes: 60, maxClockS: 60, suggestNames: true, summary: true, check: false, marks: ['Junction', 'Station', 'Problem', 'Note'], offS: 20, mapFromStart: true, copyWaitMin: 30, pictureSide: 2560 };
export const MAX_KINDS = 8;

/** Settings from an older version, or damaged ones: takes what fits and the default for the rest. */
export function readWorkflow(text: string | null): Workflow {
  let given: Partial<Record<keyof Workflow, unknown>> = {};
  try {
    given = JSON.parse(text ?? '{}') ?? {};
  } catch {
    // the defaults, then
  }
  const out: Workflow = { ...WORKFLOW };
  for (const key of ['checklist', 'suggestNames', 'summary', 'check', 'mapFromStart'] as const) if (typeof given[key] === 'boolean') out[key] = given[key];
  for (const key of ['minMinutes', 'maxClockS', 'offS'] as const) if (typeof given[key] === 'number' && given[key] >= 0 && Number.isFinite(given[key])) out[key] = given[key];
  if (typeof given.copyWaitMin === 'number' && Number.isInteger(given.copyWaitMin) && given.copyWaitMin > 0) out.copyWaitMin = given.copyWaitMin;
  if (typeof given.pictureSide === 'number' && given.pictureSide >= 640 && given.pictureSide <= 8000) out.pictureSide = Math.round(given.pictureSide);
  if (Array.isArray(given.marks)) out.marks = kinds(given.marks.filter((k) => typeof k === 'string').join(','));
  return out;
}

/** "Junction, Station" as typed in the settings */
export function kinds(text: string): string[] {
  const found = [...new Set(text.split(',').map((k) => [...k.trim()].slice(0, 40).join('')).filter(Boolean))].slice(0, MAX_KINDS);
  return found.length ? found : WORKFLOW.marks;
}

// --- before the start --------------------------------------------------------------------------------------------------

export type Check = { id: string; name: string; state: 'ok' | 'look' | 'bad' | 'unknown'; text: string };

/** @param phoneMs the phone's time when this status arrived */
export function checklist(status: Status, w: Workflow, phoneMs: number): Check[] {
  const { lidars, storage, system, state } = status;
  const alert = (code: string) => status.alerts.some((a) => a.code === code);
  const flow = (key: 'points_ok' | 'imu_ok', lost: string): Check['state'] =>
    alert(lost) || lidars.some((l) => l[key] === false) ? 'bad' : lidars.length && lidars.every((l) => l[key]) ? 'ok' : 'unknown';
  const say = (s: Check['state'], ok: string, bad: string) => (s === 'ok' ? ok : s === 'unknown' ? 'not known' : bad);

  const points = state === 'lidar_error' || alert('lidar_not_found') || alert('lidar_no_power') ? 'bad' : flow('points_ok', 'lidar_lost');
  const rest = status.lidar_rest && points !== 'bad' ? (status.lidar_rest === 'waking' ? 'is waking up' : 'rests, a start wakes it') : null;
  const motion = flow('imu_ok', 'imu_lost');
  const reported = points === 'bad' ? null : alert('lidar_fault') ? 'reports a fault' : alert('lidar_dirty') ? 'window dirty or covered' : null;
  const serious = status.alerts.some((a) => a.code === 'lidar_fault' && a.severity === 'critical');
  const left = storage.minutes_left;
  const disk: Check['state'] = storage.writable === false || alert('storage_missing') || alert('storage_very_low') ? 'bad'
    : storage.writable == null || left == null ? 'unknown' : left < w.minMinutes || alert('storage_low') ? 'look' : 'ok';
  const power: Check['state'] = alert('lidar_no_power') || alert('lidar_voltage') ? 'bad' : system.under_voltage || system.throttled ? 'look' : system.under_voltage == null ? 'unknown' : 'ok';
  const heat: Check['state'] = alert('hot') || alert('lidar_hot') ? 'look' : system.cpu_temp_c == null ? 'unknown' : 'ok';
  const off = system.time ? (Date.parse(system.time) - phoneMs) / 1000 : NaN;
  const clock: Check['state'] = Number.isNaN(off) ? 'unknown' : Math.abs(off) > w.maxClockS ? 'look' : 'ok';
  const program: Check['state'] = state === 'offline' ? 'bad' : state === 'starting' ? 'look' : status.limited ? 'unknown' : 'ok';
  return [
    { id: 'program', name: 'Recording program', state: program,
      text: state === 'offline' ? 'does not answer' : state === 'starting' ? 'still starting' : status.limited ? 'original software, few checks' : 'ready' },
    reported ? { id: 'lidar', name: 'Lidar', state: serious ? 'bad' : 'look', text: reported } : rest ? { id: 'lidar', name: 'Lidar', state: 'ok', text: rest } : { id: 'lidar', name: 'Lidar', state: points, text: say(points, 'sends points', alert('lidar_no_power') ? 'has no power' : 'no points: check the cable') },
    rest ? { id: 'motion', name: 'Motion data', state: 'ok', text: 'comes with the lidar' } : { id: 'motion', name: 'Motion data', state: motion, text: say(motion, 'arrives', 'missing: restart the scanner') },
    { id: 'disk', name: 'USB stick', state: disk,
      text: storage.writable === false || alert('storage_missing') ? 'missing or not writable' : left == null ? 'not known' : `${minutes(left)} left` },
    { id: 'power', name: 'Power', state: power, text: say(power, 'voltage fine', system.under_voltage || alert('lidar_no_power') || alert('lidar_voltage') ? 'too weak: charge or change the battery' : 'computer slowed down') },
    { id: 'heat', name: 'Temperature', state: heat, text: alert('lidar_hot') ? 'the lidar is hot' : system.cpu_temp_c == null ? 'not known' : `${Math.round(system.cpu_temp_c)} °C` },
    { id: 'clock', name: 'Clock', state: clock,
      text: say(clock, 'right', `${away(off)} ${off > 0 ? 'ahead' : 'behind'}. The phone's time is kept with the survey`) },
  ];
}

function away(seconds: number): string {
  const s = Math.abs(seconds);
  const [n, unit] = s < 120 ? [s, 'second'] : s < 7200 ? [s / 60, 'minute'] : s < 172800 ? [s / 3600, 'hour'] : [s / 86400, 'day'];
  return `${Math.round(n)} ${unit}${Math.round(n) === 1 ? '' : 's'}`;
}

export function checkSummary(checks: Check[]): { text: string; tone: Tone } {
  const names = (state: Check['state']) => checks.filter((c) => c.state === state).map((c) => c.name);
  const [bad, look, unknown] = [names('bad'), names('look'), names('unknown')];
  if (bad.length) return { text: `Not ready: ${bad.join(', ')}`, tone: 'bad' };
  if (look.length) return { text: `Look at: ${look.join(', ')}`, tone: 'warning' };
  if (unknown.length) return { text: `Fine, but not known: ${unknown.join(', ')}`, tone: 'quiet' };
  return { text: 'All checks fine', tone: 'good' };
}

// --- names ---------------------------------------------------------------------------------------------------------------

/** "Main passage 3" after "Main passage 2", from the newest survey with a name (of this project, if one is given). */
export function nextName(surveys: Survey[], project: string): string {
  const wanted = project.trim().toLowerCase();
  const own = surveys.filter((s) => s.name && (!wanted || (s.project ?? '').toLowerCase() === wanted));
  if (!own.length) return '';
  const taken = new Set(own.map((s) => s.name!.toLowerCase()));
  const [, words, digits] = /^(.*?)(\d{0,9})$/s.exec(own[0].name!)!;
  const base = digits ? words : `${words.trimEnd()} `;
  let n = digits ? Number(digits) : 1;
  let name;
  do name = base + String(++n).padStart(digits.length, '0'); while (taken.has(name.toLowerCase()));
  return name.length <= 100 ? name : '';
}

// --- afterwards ----------------------------------------------------------------------------------------------------------

export const problemText = (code: string) => ALERT_TEXT[code as keyof typeof ALERT_TEXT]?.text ?? code.replaceAll('_', ' ');

/** What to know before leaving the place. Says only what was really checked. */
export function verdict(s: Survey): { text: string; tone: Tone } {
  if (s.active) return { text: 'Still being saved', tone: 'active' };
  if (!s.files) return { text: 'Nothing was saved', tone: 'bad' };
  const wrong: string[] = [];
  if (s.missing_files) wrong.push(`${s.missing_files} ${s.missing_files === 1 ? 'file is' : 'files are'} missing`);
  if (s.empty_files) wrong.push(`${s.empty_files} ${s.empty_files === 1 ? 'file is' : 'files are'} empty`);
  const critical = [...new Set(s.problems.filter((p) => p.severity === 'critical').map((p) => problemText(p.code)))];
  if (critical.length) wrong.push(critical.join(', '));
  if (wrong.length) return { text: `Consider repeating: ${wrong.join('; ')}`, tone: 'bad' };
  if (s.interrupted) return { text: s.segments.length > 1 ? `Interrupted: the recording has ${s.segments.length} parts` : 'Ended without Stop: the last seconds may be missing', tone: 'warning' };
  if (s.problems.length) return { text: `Saved, with warnings: ${[...new Set(s.problems.map((p) => problemText(p.code)))].join(', ')}`, tone: 'warning' };
  if (s.watched !== 'full') return { text: 'Files are there. Problems were not watched for', tone: 'quiet' };
  return { text: 'All files saved, no problems noticed', tone: 'good' };
}

const EDGE_S = 15; // the calculation needs a few seconds to begin, and is a little behind at the end

/** What the phone's calculation knows about a recording. Says so when it followed only a part. Empty: it never followed. */
export function followedRows(f: Followed | null, s: Survey): { name: string; value: string; bad?: boolean }[] {
  if (!f || f.sinceS === null || f.untilS === null) return [];
  const part = f.sinceS > EDGE_S || f.anew > 0 || (s.duration_s != null && f.untilS < s.duration_s - EDGE_S);
  const rows = [
    { name: 'Walked', value: `${part ? 'at least' : 'about'} ${Math.round(f.walkedM)} m` },
    { name: 'Tracking', value: f.losses ? `lost ${f.losses === 1 ? 'once' : `${f.losses} times`}` : 'not lost', bad: f.losses > 0 },
  ];
  if (part) rows.push({ name: 'Followed', value: `${duration(f.sinceS)} to ${duration(f.untilS)}${f.anew ? `, begun again ${f.anew === 1 ? 'once' : `${f.anew} times`}` : ''}`, bad: true });
  return rows;
}

export const markLine = (m: Mark) => `${duration(m.at_s)}  ${m.kind}${m.text ? `: ${m.text}` : ''}${m.media?.length ? ` (${countText(m.media)})` : ''}`;

/** To send to somebody. The gateway writes nearly the same beside the recording, see notes.py. */
export function notesText(s: Survey, followed: Followed | null = null): string {
  const facts = [['Project', s.project], ['Team', s.team], ['Started', when(s)], ['Duration', duration(s.duration_s)], ['Size', `${s.files ?? 0} files, ${size(s.bytes)}`],
    ['Files', s.segments.map((g) => `${g.folder} ${g.first}${g.last === null ? '' : ` to ${g.last}`}`).join(', ')],
    ...followedRows(followed, s).map((r) => [r.name, r.value])];
  const out = [s.name ?? 'Unnamed', ...facts.filter(([, v]) => v).map(([k, v]) => `${k}: ${v}`)];
  if (s.note) out.push('', s.note);
  if (s.marks.length) out.push('', 'Marks', ...s.marks.map(markLine));
  if (s.problems.length) out.push('', 'Problems', ...s.problems.map((p) => `${duration(p.at_s)}  ${problemText(p.code)}${p.lasted_s ? `, for ${duration(p.lasted_s)}` : ''}`));
  return out.join('\n') + '\n';
}

export function when(s: Survey): string {
  const iso = s.phone_started_at ?? s.started_at;
  return iso ? new Date(iso).toLocaleString() : 'time unknown';
}
