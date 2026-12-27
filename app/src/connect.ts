// The QR code of the scanner: mandeye://connect?url=http://10.55.0.1:8080&token=...&ssid=...&password=...&name=...

export type Connection = { url: string; token: string; ssid: string | null; password: string | null; name: string };

export function parseCode(text: string): Connection | null {
  const match = /^mandeye:\/\/connect\/?\?(.+)$/.exec(text.trim());
  if (!match) return null;
  const values: Record<string, string> = {};
  for (const part of match[1].split('&')) {
    const at = part.indexOf('=');
    if (at < 1) return null;
    try {
      values[part.slice(0, at)] = decodeURIComponent(part.slice(at + 1));
    } catch {
      return null;
    }
  }
  const { url, token, ssid, password, name } = values;
  if (!/^https?:\/\/[A-Za-z0-9.-]+(:\d+)?\/?$/.test(url ?? '') || !token) return null;
  return { url: url.replace(/\/$/, ''), token, ssid: ssid || null, password: password || null, name: name || 'scanner' };
}
