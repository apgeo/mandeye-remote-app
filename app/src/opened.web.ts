// The link that opened the page: http://scanner:8080/#token=...
import { type Connection, parseWebLink } from './connect.ts';

/** Reads the access code and takes it out of the address bar, so that it is not seen, shared or bookmarked. */
function take(): Connection | null {
  if (!/[#&]token=/.test(location.hash)) return null;
  const connection = parseWebLink(location.origin + '/' + location.hash);
  history.replaceState(null, '', location.pathname);
  return connection;
}

const first = take(); // at once, not only when the screens are ready

export const opened = async (): Promise<Connection | null> => first;

/** The same page is still open and another link to it is followed. */
export function onOpened(handle: (c: Connection) => void): () => void {
  const read = () => {
    const connection = take();
    if (connection) handle(connection);
  };
  addEventListener('hashchange', read);
  return () => removeEventListener('hashchange', read);
}
