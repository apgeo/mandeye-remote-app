const TAP_PX = 12; // a finger in a glove is not quite still
const TAP_MS = 700;
const SHIFT_PX = 24; // two fingers that only move apart or together never keep their middle exactly

type View = {
  turn: number; height: number; distance: number; readonly farthest: number; request(): void;
  /** Shifts the picture by so many CSS pixels. */
  shift(x: number, y: number): void;
  /** Set while taps are wanted. Only then a finger has to move a little before the view turns. */
  tap: ((x: number, y: number) => void) | null;
};

/** Drag to turn, two fingers or the wheel to zoom, two fingers or the right button to shift. A tap is one finger that neither moves nor stays. */
export function controls(canvas: HTMLCanvasElement, view: View): () => void {
  let tap: { x: number; y: number; time: number } | null = null; // where it may become one
  let shifting = false;
  let began = [0, 0]; // where the middle of two fingers was
  const fingers = new Map<number, { x: number; y: number }>();
  const spread = () => {
    const [a, b] = [...fingers.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  const middle = () => {
    const [a, b] = [...fingers.values()];
    return [(a.x + b.x) / 2, (a.y + b.y) / 2];
  };
  const zoom = (factor: number) => {
    view.distance = Math.min(view.farthest, Math.max(1, view.distance / factor));
    view.request();
  };
  const down = (e: PointerEvent) => {
    canvas.setPointerCapture(e.pointerId);
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    shifting = e.button === 2;
    if (fingers.size === 2) began = middle();
    tap = view.tap && fingers.size === 1 && e.button === 0 ? { x: e.clientX, y: e.clientY, time: e.timeStamp } : null;
  };
  const move = (e: PointerEvent) => {
    const old = fingers.get(e.pointerId);
    if (!old) return;
    if (tap && Math.hypot(e.clientX - tap.x, e.clientY - tap.y) <= TAP_PX) return; // not turned yet, so that the point stays under the finger
    tap = null;
    const [before, from] = fingers.size === 2 ? [spread(), middle()] : [0, [0, 0]];
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (fingers.size === 2) {
      const to = middle();
      if (shifting) view.shift(to[0] - from[0], to[1] - from[1]);
      else shifting = Math.hypot(to[0] - began[0], to[1] - began[1]) > SHIFT_PX;
      if (before > 0 && spread() > 0) zoom(spread() / before);
    } else if (shifting) {
      view.shift(e.clientX - old.x, e.clientY - old.y);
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
    shifting = false; // the finger that is left turns the view
    if (tap && e.timeStamp - tap.time <= TAP_MS) {
      const box = canvas.getBoundingClientRect();
      view.tap?.(tap.x - box.left, tap.y - box.top);
    }
    tap = null;
  };
  const cancel = (e: PointerEvent) => {
    fingers.delete(e.pointerId);
    tap = null;
  };
  const menu = (e: Event) => e.preventDefault(); // the right button shifts
  const wheel = (e: WheelEvent) => {
    e.preventDefault(); // neither scroll nor enlarge the page
    const lines = e.deltaMode === 1 ? 33 : 1; // Firefox may count in lines
    zoom(Math.exp(-e.deltaY * lines * (e.ctrlKey ? 0.01 : 0.0015))); // with ctrl: two fingers on a touchpad
  };
  const all = { pointerdown: down, pointermove: move, pointerup: up, pointercancel: cancel } as const;
  for (const [name, f] of Object.entries(all)) canvas.addEventListener(name, f as EventListener);
  canvas.addEventListener('wheel', wheel, { passive: false });
  canvas.addEventListener('contextmenu', menu);
  return () => {
    for (const [name, f] of Object.entries(all)) canvas.removeEventListener(name, f as EventListener);
    canvas.removeEventListener('wheel', wheel);
    canvas.removeEventListener('contextmenu', menu);
  };
}
