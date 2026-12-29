/** Takes server-sent events apart; a piece from the network may end anywhere. Does the same as EventReader.kt. */
export class EventReader {
  private rest = '';
  private kind = 'message';
  private data: string[] = [];

  push(text: string): { kind: string; data: string }[] {
    const out: { kind: string; data: string }[] = [];
    const lines = (this.rest + text).split('\n');
    this.rest = lines.pop()!;
    for (const raw of lines) {
      const line = raw.replace(/\r$/, '');
      if (!line) {
        if (this.data.length) out.push({ kind: this.kind, data: this.data.join('\n') });
        this.kind = 'message';
        this.data = [];
      } else if (line.startsWith('event:')) this.kind = line.slice(6).trim();
      else if (line.startsWith('data:')) this.data.push(line.slice(5).replace(/^ /, ''));
    }
    return out;
  }
}
