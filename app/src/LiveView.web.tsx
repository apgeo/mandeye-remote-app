import { type CSSProperties, useEffect, useRef, useState } from 'react';
import { Text, View } from 'react-native';
import { target } from './link.web.ts';
import { controls } from './live/controls.ts';
import { Renderer } from './live/renderer.ts';
import { follow } from './live/stream.ts';
import type { LiveViewProps } from './LiveView';
import { s } from './ui.tsx';

export const FILL: CSSProperties = { position: 'absolute', inset: 0, width: '100%', height: '100%', touchAction: 'none' };

/** Makes a renderer for the canvas that follows its size. @return ends it and frees its memory */
export function attach(canvas: HTMLCanvasElement): [Renderer, () => void] {
  const renderer = new Renderer(canvas);
  const release = controls(canvas, renderer);
  const size = new ResizeObserver(() => renderer.resize(Math.round(canvas.clientWidth * devicePixelRatio), Math.round(canvas.clientHeight * devicePixelRatio)));
  size.observe(canvas);
  return [renderer, () => {
    size.disconnect();
    release();
    renderer.dispose();
  }];
}

/** Points go from the network straight to the graphics chip; React only hears the summary. */
export function LiveView(p: LiveViewProps) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [renderer, setRenderer] = useState<Renderer | null>(null);
  const [failed, setFailed] = useState(false);
  const onInfo = useRef(p.onInfo);
  onInfo.current = p.onInfo;
  const onPicture = useRef(p.onPicture);
  onPicture.current = p.onPicture;
  const onDrawn = useRef(p.onDrawn);
  onDrawn.current = p.onDrawn;
  const onPick = useRef(p.onPick);
  onPick.current = p.onPick;
  const newMap = useRef(p.mapNumber);

  useEffect(() => {
    try {
      const [made, end] = attach(canvas.current!);
      made.onDrawn = (d) => onDrawn.current(d);
      setRenderer(made);
      return end;
    } catch {
      setFailed(true);
    }
  }, []);

  useEffect(() => {
    if (!renderer) return;
    renderer.keepMs = p.seconds * 1000;
    renderer.turn = 0;
    renderer.height = p.from === 'top' ? 89 : 25;
    renderer.distance = p.from === 'top' ? 14 : 7;
    renderer.follow();
  }, [renderer, p.from, p.seconds]);

  useEffect(() => { renderer?.setLimits(p.limits); }, [renderer, p.limits]);
  useEffect(() => { renderer?.setMeasured(p.measured); }, [renderer, p.measured]);
  useEffect(() => { renderer?.follow(); }, [renderer, p.followNumber]);
  useEffect(() => {
    if (!renderer) return;
    renderer.tap = p.measuring ? (x, y) => onPick.current(renderer.pick(x, y)) : null;
    renderer.hold(p.measuring);
  }, [renderer, p.measuring]);

  useEffect(() => {
    const scanner = target();
    if (!renderer || !scanner) return;
    let begin = newMap.current !== p.mapNumber;
    newMap.current = p.mapNumber;
    renderer.map = p.source === 'map';
    const sink = {
      live: (m: Parameters<Renderer['addLive']>[0]) => renderer.addLive(m),
      map: (m: Parameters<Renderer['addMap']>[0]) => renderer.addMap(m),
      get pictures() { return renderer.pictures; },
      get mapNumber() { return renderer.mapNumber; },
    };
    let end: (() => void) | null = null;
    const change = () => { // only while it is seen; the scanner goes on with the map meanwhile
      const hidden = document.visibilityState === 'hidden';
      if (hidden) {
        end?.();
        end = null;
      } else if (!end) {
        end = follow({ ...scanner, map: p.source === 'map', begin, pointsPerSecond: p.pointsPerSecond }, sink, (info) => onInfo.current(info));
        begin = false;
      }
    };
    change();
    document.addEventListener('visibilitychange', change);
    return () => {
      document.removeEventListener('visibilitychange', change);
      end?.();
    };
  }, [renderer, p.source, p.mapNumber, p.pointsPerSecond]);

  useEffect(() => { renderer?.setMarks(p.marks); }, [renderer, p.marks]);

  // after the others, so that the picture shows what was changed together with its number
  useEffect(() => {
    const data = p.pictureNumber ? renderer?.picture() : null;
    if (data) onPicture.current(data);
  }, [renderer, p.pictureNumber]);

  return (
    <View style={{ flex: 1 }}>
      {failed ? <Text style={[s.text, { padding: 16 }]}>This browser cannot draw the view (WebGL 2 is missing).</Text>
        : <canvas ref={canvas} style={FILL} role="img" aria-label="Points of the lidar" />}
    </View>
  );
}
