// Talks to mandeye_controller's existing HTTP server (port 8003), unmodified.
// The controller answers 200 to every command, even an ignored one, so success is read from the state.

export type Status = {
  state: string;
  version?: string;
  lidar_sdk?: string;
  cpu_temp_c?: number;
  mem_available_mb?: number;
  mem_total_mb?: number;
  lidar?: {
    data_flowing?: boolean;
    LivoxLidarInfo?: { sn?: string; dev_type?: number | string };
    counters?: { lidar?: number; imu?: number };
  } | null;
  lastLazStatus?: { filename?: string; points_count?: number; size_mb?: number };
};

export type Command = 'start' | 'stop' | 'still';

const PATHS: Record<Command, string> = {
  start: '/trig/start_bag',
  stop: '/trig/stop_bag',
  still: '/trig/stopscan',
};

// States that prove the command was taken. Short states can be missed between two polls,
// so each list also holds the states that follow.
const PROOF: Record<Command, string[]> = {
  start: ['STARTING_SCAN', 'SCANNING'],
  stop: ['STOPPING', 'IDLE', 'STOPPED'],
  still: ['STARTING_STOP_SCAN', 'STOP_SCAN_IN_INITIAL_PROGRESS', 'STOP_SCAN_IN_PROGRESS', 'STOPING_STOP_SCAN'],
};

async function get(base: string, path: string, timeoutMs = 3000): Promise<string> {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), timeoutMs);
  try {
    const res = await fetch(base + path, { signal: abort.signal });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return await res.text();
  } finally {
    clearTimeout(timer);
  }
}

export async function readStatus(base: string): Promise<Status> {
  // An unknown path returns the web page with status 200, so check that this really is a status.
  const parsed = JSON.parse(await get(base, '/json/status'));
  if (typeof parsed?.state !== 'string') throw new Error('Not a MANDEYE scanner');
  return parsed;
}

export async function sendCommand(base: string, command: Command): Promise<Status> {
  await get(base, PATHS[command]);
  const deadline = Date.now() + 5000;
  let last: Status | undefined;
  while (Date.now() < deadline) {
    last = await readStatus(base);
    if (PROOF[command].includes(last.state)) return last;
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`The scanner did not accept the command (state: ${last?.state ?? 'unknown'})`);
}
