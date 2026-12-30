/** An ordinary download of the browser. @return where it is */
export async function saveText(name: string, text: string): Promise<string> {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${name.replace(/[^\p{L}\p{N} ._-]+/gu, '_')}.txt`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return `the downloads of this browser: ${a.download}`;
}
