// Which software runs where. No React here, so it can be checked directly.
import type { Info, Status } from './view.ts';

export const ORIGINAL = 'https://github.com/JanuszBedkowski/mandeye_controller';

/** Only our recorder tells what it can do, and its version. Any other one is not to be taken for ours. */
const ours = (info: Info | null) => (info?.features.length && info.controller.version) || null;

/** Whether the recorder does not answer now: only when it does, it tells its version. */
export const silent = (status: Status | null) => !status || status.state === 'offline' || status.state === 'starting';

/** current: see versionRows */
function recorder(info: Info, status: Status | null, current: boolean): string {
  const version = ours(info);
  if (!version) return silent(status) || !current ? 'does not answer yet' : 'original version, number not known';
  const build = (info.controller as { build?: string | null }).build || info.controller.hash; // build: a proper name, which later scanners may give
  return `${version} modified${build ? `, build ${build}` : ''}`;
}

/** info: null while no scanner has told it. current: it was asked for since the recorder answers; one from before says nothing about whose recorder it is */
export function versionRows(app: string, info: Info | null, status: Status | null, current: boolean): { name: string; value: string }[] {
  const rows = [{ name: 'App', value: app }];
  if (!info) return rows;
  if (info.api === 'demo') return [...rows, { name: 'Scanner', value: 'demo, made up by this app' }];
  rows.push({ name: 'Scanner service', value: info.gateway_version }, { name: 'Recorder', value: recorder(info, status, current) });
  if (info.controller.hardware) rows.push({ name: 'Hardware', value: info.controller.hardware.replace(/\.h$/, '') }); // it is the name of a file
  return rows;
}

export function versionText(info: Info | null, status: Status | null, current: boolean): string {
  const version = ours(info);
  if (version) return `The recorder on this scanner is a modified version of mandeye_controller, based on ${version}. It is not made or endorsed by the original project.`;
  const other = !!info && info.api !== 'demo' && recorder(info, status, current).startsWith('original');
  return `${other ? 'This scanner records with the original mandeye_controller. ' : ''}This app and its scanner service are made for a modified version of mandeye_controller. They are not made or endorsed by the original project.`;
}
