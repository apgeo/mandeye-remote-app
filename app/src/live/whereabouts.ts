// Where the scanner was in the last hour, from the way that it sends. Whereabouts.kt does the same on Android.
import type { MapMessage } from './messages.ts';

const NEAR_MS = 1500;
const KEEP_MS = 3_600_000;

/**
 * After a connection comes the way so far, a place for every second, and after a gap in the WiFi everything that waited, so the moment when something
 * arrives does not say when it was. The lidar's time does, and the fastest message says how far that is from this computer's.
 */
export class Whereabouts {
  private steps: { at: number; place: number[] | null }[] = []; // times of the lidar
  private before = -Infinity;
  private came = 0;
  private apart = Infinity;
  private live = false; // the places come as they are calculated, not the way so far or what has waited

  /** @param now time of this computer in ms */
  step(m: MapMessage, now: number) {
    if (m.kind === 'new' || (m.kind === 'pose' && m.time < this.before)) this.clear(); // the lidar's clock was set back
    if (m.kind !== 'pose') return;
    const later = m.time - this.before;
    if (later > 0 && later < 1000 && (now - this.came) * 2 >= later) this.live = true;
    this.before = m.time;
    this.came = now;
    this.apart = Math.min(this.apart, now - m.time);
    const s = this.steps;
    if (s.length >= 2 && s[s.length - 2].at > m.time - 250) s.pop(); // four in a second are enough
    s.push({ at: m.time, place: m.status === 1 ? [m.pose[12], m.pose[13], m.pose[14]] : null });
    while (s[0].at < m.time - KEEP_MS) s.shift();
  }

  clear() {
    this.steps = [];
    this.before = -Infinity;
    this.apart = Infinity;
    this.live = false;
  }

  /** null: not known, or not yet */
  at(ms: number): number[] | null {
    if (!this.live) return null;
    const away = (s: { at: number }) => Math.abs(s.at + this.apart - ms);
    const nearest = this.steps.reduce((a, b) => (away(a) <= away(b) ? a : b));
    return away(nearest) < NEAR_MS ? nearest.place : null;
  }
}
