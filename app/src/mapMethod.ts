// How the scanner calculates the map, and the words that explain the choices. No React here, so it can be checked directly.
import type { Schemas } from './view.ts';

export type MapMethod = Schemas['MapMethod'];
export type Method = MapMethod['method'];

export const METHOD: Record<Method, string> = { hdmapping: 'HDMapping', rko: 'RKO-LIO' };
export const METHODS = Object.keys(METHOD) as Method[];

export type Section = { title: string; text: string[] };

/** For somebody who has never heard of any of it. phone: whether this device can calculate the way itself */
export function explanation(phone: boolean): Section[] {
  return [
    { title: 'What this is about', text: [
      'While you walk, the app shows your way and a map of what the lidar has seen. To draw it, something must work out all the time where the scanner is. These settings say what does that, and how.',
      'It is a preview: to see what is covered and what is missing. The recording on the USB stick holds what the lidar measured, not this map. Nothing here changes the recording, and the exact map is made from it later, on a computer.'] },
    ...(phone ? [{ title: 'Calculated by', text: [
      'Scanner: it calculates and sends the finished map. Every phone that looks sees the same one. This spares the battery of the phone. The app shows when the way is lost, but cannot tell you of other problems on the way.',
      'Phone: the scanner sends thinned points, and this phone calculates. Only so can it warn you, for example of a poor view or a tilted map, and straighten the map when you come back to a place. It takes more battery and a better WiFi link. After a gap in the WiFi the phone fetches what it missed, up to 2 minutes.',
      'Both: each calculates by itself, and the app tells you when they disagree. It takes the most power. Useful to find out how far the map can be trusted.'] }] : []),
    { title: 'Method on the scanner', text: [
      `HDMapping: the usual choice. ${phone ? 'It is what the phone calculates with, too, and' : 'It'} belongs to the program that makes the exact map later. On five test recordings the live way was typically 2 to 3 cm off the exact one after 10 m. It uses more points, and more of the scanner's processor in very large rooms.`,
      'RKO-LIO: another method, with fewer points. On the same recordings it was typically 4 to 7 cm off. Try it in a place where HDMapping loses the way.',
      'This is a setting of the scanner. It holds for every phone, and stays when the scanner is switched off. Changing it begins a new map.',
      ...(phone ? ['With "Both", choose RKO-LIO here. Otherwise phone and scanner calculate in the same way, and may agree even where both are wrong.'] : [])] },
    ...(phone ? [{ title: 'Quality', text: [
      'It is for the calculation on the phone. The scanner always chooses by itself.',
      'Automatic: as exact as the phone can manage, and faster when it falls behind or gets hot. Right for nearly everybody.',
      'Fast: for an older phone, or to save battery. In passages hardly less exact, but it loses the way sooner where there is little to see.',
      'Balanced and Precise: always the same, also when the phone gets hot.'] }] : []),
  ];
}
