// The QR code of the scanner: mandeye://connect?url=http://10.55.0.1:8080&token=...&ssid=...&password=...&name=...

export type Connection = { url: string; token: string; ssid: string | null; password: string | null; name: string };

function pairs(text: string): Record<string, string> | null {
  const values: Record<string, string> = {};
  for (const part of text.split('&')) {
    const at = part.indexOf('=');
    if (at < 1) return null;
    try {
      values[part.slice(0, at)] = decodeURIComponent(part.slice(at + 1));
    } catch {
      return null;
    }
  }
  return values;
}

function connection({ url, token, ssid, password, name }: Record<string, string>): Connection | null {
  if (!/^https?:\/\/[A-Za-z0-9.-]+(:\d+)?\/?$/.test(url ?? '') || !token) return null;
  return { url: url.replace(/\/$/, ''), token, ssid: ssid || null, password: password || null, name: name || 'scanner' };
}

export function parseCode(text: string): Connection | null {
  const match = /^mandeye:\/\/connect\/?\?(.+)$/.exec(text.trim());
  const values = match && pairs(match[1]);
  return values ? connection(values) : null;
}

/** The link for a browser: http://10.55.0.1:8080/#token=... The part after # is never sent over the network. */
export function parseWebLink(text: string): Connection | null {
  const match = /^(https?:\/\/[^/?#]+)\/?#(.+)$/.exec(text.trim());
  const values = match && pairs(match[2]);
  return values ? connection({ token: values.token, name: values.name, url: match[1] }) : null;
}

export const webLink = (url: string, token: string) => `${url}/#token=${encodeURIComponent(token)}`;

/** What someone typed: "10.55.0.1:8080", with or without http:// */
export function typed(address: string, token: string): Connection | null {
  const url = address.trim();
  return connection({ url: /^https?:\/\//.test(url) ? url : `http://${url}`, token: token.trim() });
}
