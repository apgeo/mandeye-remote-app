// What the app asks of the scanner, whatever carries the request: the Kotlin service or the browser.
import type { ScannerLink } from './link.ts';

export type Send = (method: string, path: string, body: string | null) => Promise<{ code: number; body: string }>;

/** The scanner answered, but did not do it. */
export class Refused extends Error {
  code: number;

  constructor(code: number, message: string) {
    super(message);
    this.code = code;
  }
}

export function calls(send: Send): Pick<ScannerLink, 'command' | 'surveys' | 'describe' | 'mark' | 'unmark' | 'info' | 'powerOff'> {
  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const answer = await send(method, path, body === undefined ? null : JSON.stringify(body));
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
    describe: (id, details) => request('PUT', `/v1/surveys/${encodeURIComponent(id)}`, details),
    mark: (survey, id, mark) => request('PUT', `/v1/surveys/${encodeURIComponent(survey)}/marks/${id}`, mark),
    unmark: (survey, id) => request('DELETE', `/v1/surveys/${encodeURIComponent(survey)}/marks/${id}`),
    info: () => request('GET', '/v1/info'),
    powerOff: (anyway) => request('POST', '/v1/power/off', { anyway }),
  };
}
