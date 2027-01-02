// What the app asks of the scanner, whatever carries the request: the Kotlin service or the browser.
import type { ScannerLink } from './link.ts';
import { maintenance } from './maintenance.ts';

type Answer = { code: number; body: string };
/** Sends a file of this phone, known by its name. */
export type SendFile = (path: string, name: string) => Promise<Answer>;
export type Send = (method: string, path: string, body: string | null) => Promise<{ code: number; body: string }>;

/** The scanner answered, but did not do it. */
export class Refused extends Error {
  code: number;

  constructor(code: number, message: string) {
    super(message);
    this.code = code;
  }
}

export function calls(send: Send, sendFile: SendFile = async () => { throw new Refused(400, 'This cannot be sent from here.'); }):
  Pick<ScannerLink, 'command' | 'surveys' | 'describe' | 'mark' | 'unmark' | 'attach' | 'detach' | 'info' | 'maintenance' | 'stickFolder' | 'stickFile' | 'wake' | 'powerOff'> {
  const request = async <T>(method: string, path: string, body?: unknown) => read<T>(await send(method, path, body === undefined ? null : JSON.stringify(body)));
  const media = (survey: string, mark: string, name: string) => `/v1/surveys/${encodeURIComponent(survey)}/marks/${mark}/media/${name}`;

  function read<T>(answer: Answer): T {
    let data: any = null;
    try {
      data = JSON.parse(answer.body);
    } catch {
      // older software answers in plain text when it does not know a request
    }
    if (answer.code !== 200 || data === null) throw new Refused(answer.code, data?.message ?? `The scanner answered ${answer.code}`);
    return data as T;
  }

  return {
    command: (command, details) => request('POST', `/v1/recording/${command}`, { ...details, phone_time: new Date().toISOString() }),
    surveys: () => request('GET', '/v1/surveys'),
    describe: (id, details, expected) => request('PUT', `/v1/surveys/${encodeURIComponent(id)}`, { ...details, expected_name: expected }), // undefined is left out
    mark: (survey, id, mark) => request('PUT', `/v1/surveys/${encodeURIComponent(survey)}/marks/${id}`, mark),
    unmark: (survey, id) => request('DELETE', `/v1/surveys/${encodeURIComponent(survey)}/marks/${id}`),
    attach: async (survey, mark, name) => read(await sendFile(media(survey, mark, name), name)),
    detach: (survey, mark, name) => request('DELETE', media(survey, mark, name)),
    info: () => request('GET', '/v1/info'),
    maintenance: maintenance(request),
    stickFolder: (path, from) => request('GET', `/v1/stick/folder?path=${encodeURIComponent(path)}&from=${from}`),
    stickFile: (path) => request('GET', `/v1/stick/file?path=${encodeURIComponent(path)}`),
    wake: () => request('POST', '/v1/lidar/wake'),
    powerOff: (anyway) => request('POST', '/v1/power/off', { anyway }),
  };
}
