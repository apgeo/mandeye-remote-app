// One interface for the real scanner (Kotlin service) and the demo.
import { requireNativeModule } from 'expo';
import type { Connection } from './connect.ts';
import { DemoScanner } from './demo.ts';
import type { Command, CommandResult, LinkState, Status, Survey } from './view.ts';

export type Snapshot = { link: LinkState; status: Status | null };
export type SurveyList = { available: boolean; writable: boolean; surveys: Survey[] };

export interface ScannerLink {
  watch(listener: (s: Snapshot) => void): () => void;
  command(command: Command, name: string | null): Promise<CommandResult>;
  surveys(): Promise<SurveyList>;
  rename(id: string, name: string): Promise<Survey>;
  stop(): void;
}

type Native = {
  snapshot(): { link: LinkState; status: string | null };
  start(target: string): void;
  stop(): void;
  request(method: string, path: string, body: string | null): Promise<{ code: number; body: string }>;
  addListener(event: 'onLink' | 'onStatus', listener: (e: { value: string }) => void): { remove(): void };
};

const native = () => requireNativeModule<Native>('ScannerLink');

export function connect(connection: Connection, linkLostAfterS: number): ScannerLink {
  const service = native();
  service.start(JSON.stringify({ ...connection, linkLostAfterS }));

  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const answer = await service.request(method, path, body === undefined ? null : JSON.stringify(body));
    const data = JSON.parse(answer.body);
    if (answer.code !== 200) throw new Error(data?.message ?? `The scanner answered ${answer.code}`);
    return data as T;
  }

  return {
    watch(listener) {
      const read = () => {
        const s = service.snapshot();
        listener({ link: s.link, status: s.status ? JSON.parse(s.status) : null });
      };
      const subscriptions = [service.addListener('onLink', read), service.addListener('onStatus', read)];
      read();
      return () => subscriptions.forEach((s) => s.remove());
    },
    command: (command, name) => request('POST', `/v1/recording/${command}`, { name: name || undefined, phone_time: new Date().toISOString() }),
    surveys: () => request('GET', '/v1/surveys'),
    rename: (id, name) => request('PUT', `/v1/surveys/${encodeURIComponent(id)}`, { name }),
    stop: () => service.stop(),
  };
}

export const demo = (): ScannerLink => new DemoScanner();
