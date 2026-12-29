// The link that opened the app: mandeye://connect?...
import { Linking } from 'react-native';
import { type Connection, parseCode } from './connect.ts';

export async function opened(): Promise<Connection | null> {
  const url = await Linking.getInitialURL();
  return url ? parseCode(url) : null;
}

export function onOpened(handle: (c: Connection) => void): () => void {
  const links = Linking.addEventListener('url', ({ url }) => {
    const connection = parseCode(url);
    if (connection) handle(connection);
  });
  return () => links.remove();
}
