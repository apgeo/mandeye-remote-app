// Distances between places tapped in the map, and the settings of the view. No drawing here.

/** at: x, y, z in m, in the map. walked: metres from the start until the scanner was there. mark: the place of a mark, not a point */
export type Picked = { at: number[]; walked: number | null; mark: boolean };
/** share: of the points in view that are drawn. step: one in 2 ** step points of the map is kept. away: the scanner is not in the middle */
export type Drawn = { share: number; step: number; away: boolean };

/** direction: degrees clockwise from where the scanner looked when the map began, because the map does not know north; null: straight up or down */
export function leg(a: readonly number[], b: readonly number[]): { straight: number; level: number; up: number; direction: number | null } {
  const [x, y, up] = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
  const level = Math.hypot(x, y);
  return { straight: Math.hypot(level, up), level, up, direction: level < 0.05 ? null : (Math.round(-Math.atan2(y, x) * 180 / Math.PI) + 360) % 360 };
}

export const total = (places: Picked[]) => places.slice(1).reduce((sum, p, i) => sum + leg(places[i].at, p.at).straight, 0);

const metres = (n: number) => `${n.toFixed(2)} m`;

/** What to say about the places tapped so far: one large number and lines below it. */
export function describe(places: Picked[]): { main: string; lines: string[] } {
  const last = places.at(-1);
  if (!last) return { main: 'Tap the first point', lines: ['Dragging still turns the map.'] };
  const walked = last.walked === null ? [] : [`Walked from the start to ${last.mark ? 'this mark' : 'here'}: about ${Math.round(last.walked)} m`];
  const before = places.at(-2);
  if (!before) return { main: 'Tap the next point', lines: walked };
  const { straight, level, up, direction } = leg(before.at, last.at);
  return {
    main: metres(straight),
    lines: [
      `Horizontal ${metres(level)}, height ${up < 0 ? '−' : '+'}${metres(Math.abs(up))}`,
      direction === null ? 'Straight up or down' : `Direction ${direction}° in the map, not from north: 0° is where the scanner looked at the start`,
      ...(places.length > 2 ? [`Total of ${places.length - 1} distances: ${metres(total(places))}`] : []),
      ...walked,
    ],
  };
}

// --- settings --------------------------------------------------------------------------------------------------------------

/** Guesses until they are tried on several phones, so all of them can be changed. */
export type ViewLimits = {
  millions: number; // points of a map that the phone keeps; with more, every second one is given up
  pictures: number; // per second: with fewer, far parts get fewer points
  least: number; // points in one picture, in thousands, however slow it is
  most: number; // and however fast
  finger: number; // how far from the finger a point is still found, in 1/160 inch
};
export const VIEW_LIMITS: ViewLimits = { millions: 4, pictures: 20, least: 150, most: 3000, finger: 28 };
const RANGES: Record<keyof ViewLimits, [number, number]> = { millions: [0.1, 16], pictures: [2, 60], least: [10, 2000], most: [50, 16000], finger: [8, 80] };

/** Takes what fits and the default for the rest. */
export function readViewLimits(text: string | null): ViewLimits {
  let given: Partial<Record<keyof ViewLimits, unknown>> = {};
  try {
    given = JSON.parse(text ?? '{}') ?? {};
  } catch {
    // the defaults, then
  }
  const out = { ...VIEW_LIMITS };
  for (const key of Object.keys(out) as (keyof ViewLimits)[]) {
    const [value, [low, high]] = [given[key], RANGES[key]];
    if (typeof value === 'number' && value >= low && value <= high) out[key] = value;
  }
  return out;
}

/** What is left out of the picture, if anything. */
export function drawnText(d: Drawn): string | null {
  const parts = [];
  if (d.step) parts.push(`Large map: 1 of ${2 ** d.step} points kept, evenly`);
  if (d.share < 1) parts.push(`${Math.max(1, Math.round(d.share * 100))} % of the points in view drawn, fewer far away`);
  return parts.length ? `${parts.join('. ')}.` : null;
}
