// http://scanner:8080/#measure: how fast this device draws, with invented points. Needs no scanner and no access code.
import { useRef, useState } from 'react';
import { ScrollView, Text, View } from 'react-native';
import { attach, FILL } from './LiveView.web.tsx';
import { inventedMap, inventedPicture } from './live/invented.ts';
import type { Renderer } from './live/renderer.ts';
import { Button, Card, color, Row, s } from './ui.tsx';

const SECONDS = 8;
const CASES = [0, 100_000, 500_000, 1_600_000]; // 0: the live view

export type Result = {
  points: number; picturesPerSecond: number; slowestPerSecond: number; msPerPicture: number; graphicsMB: number; javascriptMB: number | null; width: number; height: number; chip: string;
};

const nextFrame = () => new Promise<number>((done) => requestAnimationFrame(done));

/** Waits until the graphics chip has really finished: only a read pixel proves that. */
function finish(gl: WebGL2RenderingContext) {
  gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
}

async function measure(canvas: HTMLCanvasElement, renderer: Renderer, points: number, seconds: number): Promise<Result> {
  const gl = canvas.getContext('webgl2')!;
  const info = gl.getExtension('WEBGL_debug_renderer_info');
  let pictures = 0;
  const begin = performance.now();
  const add = () => { // the live view gets 20 pictures a second, whatever is drawn
    while (!points && pictures < (performance.now() - begin) / 50) renderer.addLive(inventedPicture(pictures++));
  };
  renderer.map = points > 0;
  renderer.turn = 0;
  if (points) for (const m of inventedMap(points)) renderer.addMap(m);
  for (const end = performance.now() + 1500; performance.now() < end;) { // fill up and settle
    add();
    renderer.draw();
    await nextFrame();
  }
  // As in use: one picture whenever the screen wants one. It cannot be faster than the screen.
  const gaps: number[] = [];
  for (let last = await nextFrame(), end = last + seconds * 1000; last < end;) {
    add();
    renderer.turn += 0.5;
    renderer.draw();
    const now = await nextFrame();
    gaps.push(now - last);
    last = now;
  }
  // The work for one picture alone, also when the screen is the limit.
  const works: number[] = [];
  for (let i = 0, end = performance.now() + 2000; i < 3 || (i < 60 && performance.now() < end); i++) {
    add();
    renderer.turn += 0.5;
    const start = performance.now();
    renderer.draw();
    finish(gl);
    works.push(performance.now() - start);
    await nextFrame();
  }
  const sorted = (list: number[], part: number) => list.sort((a, b) => a - b)[Math.min(list.length - 1, Math.floor(list.length * part))];
  const heap = (performance as unknown as { memory?: { usedJSHeapSize: number } }).memory; // Chrome only
  return {
    points, picturesPerSecond: gaps.length * 1000 / gaps.reduce((a, b) => a + b, 0), slowestPerSecond: 1000 / sorted(gaps, 0.95), msPerPicture: sorted(works, 0.5),
    graphicsMB: renderer.graphicsBytes / 1e6, javascriptMB: heap ? heap.usedJSHeapSize / 1e6 : null,
    width: canvas.width, height: canvas.height, chip: String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER)),
  };
}

function MeasureScreen() {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [results, setResults] = useState<Result[]>([]);
  const [running, setRunning] = useState<string | null>(null);
  const [number, setNumber] = useState(0); // a fresh canvas for every case, so that none profits from the one before
  const name = (points: number) => (points ? `Map, ${points.toLocaleString('en')} points` : 'Live view');

  const run = async (cases: number[]) => {
    setResults([]);
    for (const points of cases) {
      setRunning(name(points));
      setNumber((n) => n + 1);
      await nextFrame();
      await nextFrame();
      const [renderer, end] = attach(canvas.current!);
      await nextFrame();
      try {
        const result = await measure(canvas.current!, renderer, points, SECONDS);
        setResults((all) => [...all, result]);
      } finally {
        end();
      }
    }
    setRunning(null);
  };

  return (
    <View style={{ flex: 1, backgroundColor: color.back }}>
      <View style={{ flex: 1 }}><canvas key={number} ref={canvas} style={FILL} /></View>
      <ScrollView style={{ flex: 1 }} contentContainerStyle={{ padding: 12, gap: 10 }}>
        <Text style={s.text} testID="running">{running ? `Measuring: ${running}. Leave the phone alone.` : 'How fast this device draws invented points. Takes about a minute.'}</Text>
        {!running && <Button testID="measure" tone="active" label="Measure" onPress={() => run(CASES)} />}
        {results.length > 0 && <Text style={s.dim}>{`${results[0].chip}, ${results[0].width} x ${results[0].height} pixels`}</Text>}
        {results.map((r) => (
          <Card key={r.points}>
            <Text style={s.heading}>{name(r.points)}</Text>
            <Row name="Pictures per second" value={`${r.picturesPerSecond.toFixed(1)} (slowest ${r.slowestPerSecond.toFixed(1)})`} />
            <Row name="Work for one picture" value={`${r.msPerPicture.toFixed(1)} ms`} />
            <Row name="Graphics memory for points" value={`${r.graphicsMB.toFixed(1)} MB`} />
            {r.javascriptMB !== null && <Row name="Memory of the page" value={`${r.javascriptMB.toFixed(0)} MB`} />}
          </Card>
        ))}
        {!running && results.length > 0 && <Text testID="results" style={s.dim} selectable>{JSON.stringify(results)}</Text>}
      </ScrollView>
    </View>
  );
}

export const Measure = location.hash === '#measure' ? MeasureScreen : null;
