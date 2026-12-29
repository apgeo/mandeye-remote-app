/** Saves the text as a file: a page without https may not hand anything to another app. */
export async function share(title: string, text: string) {
  const url = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `${title.replace(/[^\p{L}\p{N} ._-]+/gu, '_')}.txt`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
