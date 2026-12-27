/** Drag to turn, two fingers or the wheel to zoom. */
export function controls(canvas: HTMLCanvasElement, view: { turn: number; height: number; distance: number; request(): void }): () => void {
  const fingers = new Map<number, { x: number; y: number }>();
  const spread = () => {
    const [a, b] = [...fingers.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  const zoom = (factor: number) => {
    view.distance = Math.min(80, Math.max(1, view.distance / factor));
    view.request();
  };
  const down = (e: PointerEvent) => {
    canvas.setPointerCapture(e.pointerId);
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  };
  const move = (e: PointerEvent) => {
    const old = fingers.get(e.pointerId);
    if (!old) return;
    const before = fingers.size === 2 ? spread() : 0;
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (fingers.size === 2) {
      if (before > 0 && spread() > 0) zoom(spread() / before);
    } else if (fingers.size === 1) {
      const degrees = 0.3 * devicePixelRatio; // Android counts the same in screen pixels
      view.turn = (view.turn - (e.clientX - old.x) * degrees) % 360;
      view.height = Math.min(89, Math.max(-89, view.height + (e.clientY - old.y) * degrees));
      view.request();
    }
  };
  const up = (e: PointerEvent) => {
    move(e); // the last piece of the way may only be told here
    fingers.delete(e.pointerId);
  };
  const cancel = (e: PointerEvent) => { fingers.delete(e.pointerId); };
  const wheel = (e: WheelEvent) => {
    e.preventDefault(); // neither scroll nor enlarge the page
    const lines = e.deltaMode === 1 ? 33 : 1; // Firefox may count in lines
    zoom(Math.exp(-e.deltaY * lines * (e.ctrlKey ? 0.01 : 0.0015))); // with ctrl: two fingers on a touchpad
  };
  const all = { pointerdown: down, pointermove: move, pointerup: up, pointercancel: cancel } as const;
  for (const [name, f] of Object.entries(all)) canvas.addEventListener(name, f as EventListener);
  canvas.addEventListener('wheel', wheel, { passive: false });
  return () => {
    for (const [name, f] of Object.entries(all)) canvas.removeEventListener(name, f as EventListener);
    canvas.removeEventListener('wheel', wheel);
  };
}
