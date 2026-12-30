// Which software runs where. No React here, so it can be checked directly.
import type { Info, Status } from './view.ts';

export const ORIGINAL = 'https://github.com/JanuszBedkowski/mandeye_controller';

/** Only our recorder tells what it can do, and its version. Any other one is not to be taken for ours. */
const ours = (info: Info | null) => (info?.features.length && info.controller.version) || null;

/** status: whether the recorder answers at all */
function recorder(info: Info, status: Status | null): string {
  const version = ours(info);
  if (!version) return !status || status.state === 'offline' || status.state === 'starting' ? 'does not answer yet' : 'original version, number not known';
  const build = (info.controller as { build?: string | null }).build || info.controller.hash; // build: a proper name, which later scanners may give
  return build ? `${version}, build ${build}` : version;
}

/** info: null while no scanner has told it */
export function versionRows(app: string, info: Info | null, status: Status | null): { name: string; value: string }[] {
  const rows = [{ name: 'App', value: app }];
  if (!info) return rows;
  if (info.api === 'demo') return [...rows, { name: 'Scanner', value: 'demo, made up by this app' }];
  rows.push({ name: 'Scanner service', value: info.gateway_version }, { name: 'Recorder', value: recorder(info, status) });
  if (info.controller.hardware) rows.push({ name: 'Hardware', value: info.controller.hardware.replace(/\.h$/, '') }); // it is the name of a file
  return rows;
}

export function versionText(info: Info | null, status: Status | null): string {
  const version = ours(info);
  if (version) return `The recorder on this scanner is a modified version of mandeye_controller, based on ${version}. It is not made or endorsed by the original project.`;
  const other = !!info && info.api !== 'demo' && recorder(info, status).startsWith('original');
  return `${other ? 'This scanner records with the original mandeye_controller. ' : ''}This app and its scanner service are made for a modified version of mandeye_controller. They are not made or endorsed by the original project.`;
}
