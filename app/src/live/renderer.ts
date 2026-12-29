// Draws the live points, or the map with the way walked. The same picture as LiveView.kt draws on Android.
import { level, type LiveMessage, type MapMessage, type Matrix, POINT_BYTES, STILL } from './messages.ts';

const CAPACITY = 300_000;
export const MAP_CAPACITY = 1_600_000; // more than track.py ever sends
const MAP_BEGIN = 100_000;
const WAY = 30_000;
const QUIET_MS = 250;
const MARK_SIZE = 16; // CSS pixels
const PICTURE_SIDE = 800;
const PLACE = 0, BRIGHT = 1; // of points
const FROM = 0, TO = 1, CORNER = 2; // of lines

const VERTEX = `
  uniform mat4 camera, level;
  uniform float fade, middle;
  attribute vec3 place;
  attribute float bright;
  varying vec3 color;
  void main() {
    vec4 p = level * vec4(place * 0.01, 1.0);
    gl_Position = camera * p;
    gl_PointSize = fade < 0.0 ? -fade : clamp(22.0 / gl_Position.w, 2.0, 9.0); // below 0: a mark of that size
    float h = clamp((p.z - middle + 2.0) / 5.0, 0.0, 1.0); // 2 m below to 3 m above the scanner
    vec3 c = h < 0.5 ? mix(vec3(0.15, 0.45, 1.0), vec3(0.2, 0.9, 0.55), h * 2.0) : mix(vec3(0.2, 0.9, 0.55), vec3(1.0, 0.8, 0.2), h * 2.0 - 1.0);
    color = fade < 0.0 ? mix(vec3(1.0, 0.95, 0.0), vec3(1.0, 0.25, 0.2), bright) : c * (0.6 + 0.4 * min(1.0, bright * 3.0)) * fade;
  }`;
const FRAGMENT = `
  precision mediump float;
  varying vec3 color;
  void main() { gl_FragColor = vec4(color, 1.0); }`;

// Browsers draw lines one pixel wide, so every piece of a line is a strip of two triangles that faces the viewer.
const LINE_VERTEX = `
  uniform mat4 camera, level;
  uniform vec2 screen; // pixels
  uniform float width;
  attribute vec3 from, to;
  attribute vec2 corner; // 0 or 1: which end; -1 or 1: which side
  void main() {
    vec4 a = camera * level * vec4(from * 0.01, 1.0);
    vec4 b = camera * level * vec4(to * 0.01, 1.0);
    const float near = 0.1;
    if (a.w < near && b.w < near) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); return; }
    if (a.w < near) a = mix(a, b, (near - a.w) / (b.w - a.w)); // cut off what is behind the viewer
    if (b.w < near) b = mix(b, a, (near - b.w) / (a.w - b.w));
    vec2 along = (b.xy / b.w - a.xy / a.w) * screen;
    along = length(along) > 0.001 ? normalize(along) : vec2(1.0, 0.0);
    vec4 p = corner.x < 0.5 ? a : b;
    vec2 out_ = vec2(-along.y, along.x) * corner.y + along * (corner.x * 2.0 - 1.0); // a little longer, so that joints close
    gl_Position = vec4(p.xy + out_ * width / screen * p.w, p.zw);
  }`;
const LINE_FRAGMENT = `
  precision mediump float;
  void main() { gl_FragColor = vec4(1.0); }`;

type Program = { program: WebGLProgram; at: (name: string) => WebGLUniformLocation | null };
type Things = {
  points: Program; lines: Program; live: WebGLBuffer; map: WebGLBuffer; way: WebGLBuffer; marks: WebGLBuffer;
  livePoints: WebGLVertexArrayObject; mapPoints: WebGLVertexArrayObject; markPoints: WebGLVertexArrayObject; wayLine: WebGLVertexArrayObject; marker: WebGLVertexArrayObject;
};

function multiply(a: Matrix, b: Matrix): Matrix {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) out[4 * c + r] += a[4 * k + r] * b[4 * c + k];
  return out;
}

/** Looks from `distance` behind and above the place (x, y, z); turn and height in degrees. */
export function cameraMatrix(turn: number, height: number, distance: number, [x, y, z]: number[], aspect: number): Matrix {
  const [a, h] = [turn * Math.PI / 180, height * Math.PI / 180];
  const [sinA, cosA, sinH, cosH] = [Math.sin(a), Math.cos(a), Math.sin(h), Math.cos(h)];
  // the scanner looks along x; right, up and backward of the viewer are the rows of the rotation
  const right = [sinA, -cosA, 0], up = [sinH * cosA, sinH * sinA, cosH], back = [-cosH * cosA, -cosH * sinA, sinH];
  const eye = [x + distance * back[0], y + distance * back[1], z + distance * back[2]];
  const moved = (row: number[]) => -(row[0] * eye[0] + row[1] * eye[1] + row[2] * eye[2]);
  const view = new Float32Array([right[0], up[0], back[0], 0, right[1], up[1], back[1], 0, right[2], up[2], back[2], 0, moved(right), moved(up), moved(back), 1]);
  const [near, far] = [0.1, 400];
  const f = 1 / Math.tan((aspect < 1 ? 70 : 50) * Math.PI / 360);
  return multiply(new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0]), view);
}

/** Marks as points of the buffers, in cm; a fourth value of 1 makes it red, for a problem. A mark with a value that is not a finite number is left out. */
export function markPlaces(marks: number[][]): Int16Array<ArrayBuffer> {
  const good = marks.filter((m) => [0, 1, 2].every((i) => Number.isFinite(m[i])));
  const out = new Int16Array(4 * good.length);
  good.forEach((m, k) => out.set([...[0, 1, 2].map((i) => Math.max(-32000, Math.min(32000, Math.trunc(m[i] * 100)))), m[3] ? 255 : 0], 4 * k));
  return out;
}

/** Width and height of the picture of a view of that size. */
export function pictureSize(width: number, height: number): [number, number] {
  const f = Math.min(1, PICTURE_SIDE / Math.max(width, height));
  return [Math.max(1, Math.round(width * f)), Math.max(1, Math.round(height * f))];
}

export class Renderer {
  turn = 0;
  height = 25;
  distance = 7;
  keepMs = 1000;
  pictures = 0;
  /** Points of the map did not fit any more. */
  full = false;

  private showMap = false;
  private canvas: HTMLCanvasElement;
  private gl: WebGL2RenderingContext;
  private things: Things | null = null; // null while the browser has taken the graphics memory away
  private frame = 0;
  private repeat: ReturnType<typeof setTimeout> | undefined;
  private aspect = 1;

  // Everything is also kept here, because the browser may discard the graphics memory at any time.
  private waiting: LiveMessage[] = [];
  private ring = new Uint8Array(CAPACITY * POINT_BYTES);
  private parts: { first: number; count: number; time: number }[] = [];
  private next = 0;
  private level = STILL;
  private mapData = new Uint8Array(0);
  private mapPoints = 0;
  private mapDrawn = 0;
  private pose = STILL;
  private way = new Int16Array(0);
  private steps = 0;
  private stepsDrawn = 0;
  private marks = new Int16Array(0);

  /** Throws when the browser cannot draw this. */
  constructor(canvas: HTMLCanvasElement) {
    const gl = canvas.getContext('webgl2', { alpha: false, antialias: false });
    if (!gl) throw new Error('no WebGL 2');
    this.canvas = canvas;
    this.gl = gl;
    canvas.addEventListener('webglcontextlost', this.lost);
    canvas.addEventListener('webglcontextrestored', this.restored);
    this.create();
  }

  get map() { return this.showMap; }

  set map(value: boolean) {
    this.showMap = value;
    if (!value) this.forget();
    this.request();
  }

  /** Bytes of the points and the way in the graphics memory. The page keeps the same again; the picture itself is not counted. */
  get graphicsBytes() { return this.ring.length + this.mapData.length + WAY * POINT_BYTES; }

  dispose() {
    cancelAnimationFrame(this.frame);
    clearTimeout(this.repeat);
    this.canvas.removeEventListener('webglcontextlost', this.lost);
    this.canvas.removeEventListener('webglcontextrestored', this.restored);
    this.things = null;
    // Frees everything at once. Otherwise it stays until the garbage collection, and browsers allow only a few of these.
    this.gl.getExtension('WEBGL_lose_context')?.loseContext();
    this.mapData = this.ring = new Uint8Array(0);
    this.waiting = [];
  }

  private lost = (e: Event) => {
    e.preventDefault(); // otherwise it never comes back
    this.things = null;
  };

  private restored = () => {
    this.create();
    this.request();
  };

  // --- what is to be seen ----------------------------------------------------------------------------------------------

  addLive(m: LiveMessage) {
    this.waiting.push(m);
    if (this.waiting.length > 40) this.waiting.shift(); // nothing is being drawn
    this.request();
  }

  /** Copied at once, so nothing piles up here however slow the drawing is. */
  addMap(m: MapMessage) {
    if (m.kind === 'new') this.forget();
    else if (m.kind === 'points') this.addPoints(m.points);
    else {
      this.pose = m.pose;
      this.addStep();
      this.request();
    }
  }

  setMarks(marks: number[][]) {
    this.marks = markPlaces(marks);
    if (this.things) { // otherwise when the graphics memory comes back
      this.gl.bindBuffer(this.gl.ARRAY_BUFFER, this.things.marks);
      this.gl.bufferData(this.gl.ARRAY_BUFFER, this.marks, this.gl.DYNAMIC_DRAW);
    }
    this.request();
  }

  private forget() {
    this.mapData = new Uint8Array(0);
    this.way = new Int16Array(0);
    this.mapPoints = this.mapDrawn = this.steps = this.stepsDrawn = 0;
    this.pose = STILL;
    this.full = false;
    this.size(this.things?.map, 0);
  }

  private addPoints(points: Uint8Array) {
    const count = Math.min(points.length / POINT_BYTES, MAP_CAPACITY - this.mapPoints);
    if (count * POINT_BYTES < points.length) this.full = true;
    const need = (this.mapPoints + count) * POINT_BYTES;
    if (need > this.mapData.length) {
      let size = Math.max(this.mapData.length, MAP_BEGIN * POINT_BYTES);
      while (size < need) size *= 2;
      const larger = new Uint8Array(Math.min(size, MAP_CAPACITY * POINT_BYTES));
      larger.set(this.mapData.subarray(0, this.mapPoints * POINT_BYTES));
      this.mapData = larger;
      this.size(this.things?.map, larger.length);
      this.mapDrawn = 0; // the larger buffer is still empty
    }
    this.mapData.set(points.subarray(0, count * POINT_BYTES), this.mapPoints * POINT_BYTES);
    this.mapPoints += count;
  }

  private addStep() {
    if (!this.way.length) this.way = new Int16Array(WAY * 4);
    if (this.steps === WAY) return;
    const last = 4 * (this.steps - 1);
    const at = [12, 13, 14].map((i) => Math.max(-32000, Math.min(32000, Math.trunc(this.pose[i] * 100))));
    if (this.steps && at.reduce((sum, v, k) => sum + (v - this.way[last + k]) ** 2, 0) <= 100) return; // every 10 cm
    this.way.set(at, 4 * this.steps++);
  }

  // --- drawing ---------------------------------------------------------------------------------------------------------

  /** Asks for a picture. Several requests before the next one make one picture. */
  request = () => {
    clearTimeout(this.repeat);
    this.frame ||= requestAnimationFrame(() => {
      this.frame = 0;
      this.draw();
      // WebKit shows the last picture only when another one follows. So when it becomes quiet, draw the same once more.
      this.repeat = setTimeout(() => this.draw(), QUIET_MS);
    });
  };

  resize(width: number, height: number) {
    this.canvas.width = Math.max(1, width);
    this.canvas.height = Math.max(1, height);
    this.aspect = this.canvas.width / this.canvas.height;
    this.request();
  }

  private size(buffer: WebGLBuffer | undefined, bytes: number) {
    if (!buffer) return;
    this.gl.bindBuffer(this.gl.ARRAY_BUFFER, buffer);
    this.gl.bufferData(this.gl.ARRAY_BUFFER, bytes, this.gl.DYNAMIC_DRAW);
  }

  private program(vertex: string, fragment: string, places: Record<string, number>): Program {
    const { gl } = this;
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]] as const) {
      const shader = gl.createShader(type)!;
      gl.shaderSource(shader, source);
      gl.compileShader(shader);
      gl.attachShader(program, shader);
      gl.deleteShader(shader);
    }
    for (const [name, place] of Object.entries(places)) gl.bindAttribLocation(program, place, name);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS) && !gl.isContextLost()) throw new Error(`shader: ${gl.getProgramInfoLog(program)}`);
    const found = new Map<string, WebGLUniformLocation | null>();
    const at = (name: string) => {
      if (!found.has(name)) found.set(name, gl.getUniformLocation(program, name));
      return found.get(name)!;
    };
    return { program, at };
  }

  /** Everything in the graphics memory, for the first time or again after a loss. */
  private create() {
    const { gl } = this;
    const array = (fill: () => void) => {
      const a = gl.createVertexArray();
      gl.bindVertexArray(a);
      fill();
      gl.bindVertexArray(null);
      return a;
    };
    const pointsFrom = (buffer: WebGLBuffer) => array(() => {
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.enableVertexAttribArray(PLACE);
      gl.vertexAttribPointer(PLACE, 3, gl.SHORT, false, POINT_BYTES, 0);
      gl.enableVertexAttribArray(BRIGHT);
      gl.vertexAttribPointer(BRIGHT, 1, gl.UNSIGNED_BYTE, true, POINT_BYTES, 6);
    });
    const corners = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, corners);
    gl.bufferData(gl.ARRAY_BUFFER, new Int8Array([0, -1, 0, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    const linesFrom = (buffer: WebGLBuffer, step: number) => array(() => { // one strip for every two neighbouring points
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      for (const [place, offset] of [[FROM, 0], [TO, POINT_BYTES]]) {
        gl.enableVertexAttribArray(place);
        gl.vertexAttribPointer(place, 3, gl.SHORT, false, step, offset);
        gl.vertexAttribDivisor(place, 1);
      }
      gl.bindBuffer(gl.ARRAY_BUFFER, corners);
      gl.enableVertexAttribArray(CORNER);
      gl.vertexAttribPointer(CORNER, 2, gl.BYTE, false, 2, 0);
    });
    const [live, map, way, scanner] = [gl.createBuffer(), gl.createBuffer(), gl.createBuffer(), gl.createBuffer()];
    this.size(live, CAPACITY * POINT_BYTES);
    if (this.parts.length) gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.ring);
    this.size(map, this.mapData.length);
    this.size(way, WAY * POINT_BYTES);
    const marks = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, marks);
    gl.bufferData(gl.ARRAY_BUFFER, this.marks, gl.DYNAMIC_DRAW);
    // the scanner itself: a short line forward and one upward, in cm
    gl.bindBuffer(gl.ARRAY_BUFFER, scanner);
    gl.bufferData(gl.ARRAY_BUFFER, new Int16Array([0, 0, 0, 0, 60, 0, 0, 0, 0, 0, 0, 0, 0, 0, 25, 0]), gl.STATIC_DRAW);
    this.mapDrawn = this.stepsDrawn = 0;
    this.things = {
      points: this.program(VERTEX, FRAGMENT, { place: PLACE, bright: BRIGHT }),
      lines: this.program(LINE_VERTEX, LINE_FRAGMENT, { from: FROM, to: TO, corner: CORNER }),
      live, map, way, marks, livePoints: pointsFrom(live), mapPoints: pointsFrom(map), markPoints: pointsFrom(marks), wayLine: linesFrom(way, POINT_BYTES), marker: linesFrom(scanner, 2 * POINT_BYTES),
    };
    gl.clearColor(0.063, 0.078, 0.094, 1);
    gl.enable(gl.DEPTH_TEST);
  }

  /** Copies what is new into the graphics memory. */
  private upload(t: Things, now: number) {
    const { gl } = this;
    if (this.mapDrawn < this.mapPoints) {
      gl.bindBuffer(gl.ARRAY_BUFFER, t.map);
      gl.bufferSubData(gl.ARRAY_BUFFER, this.mapDrawn * POINT_BYTES, this.mapData, this.mapDrawn * POINT_BYTES, (this.mapPoints - this.mapDrawn) * POINT_BYTES);
      this.mapDrawn = this.mapPoints;
    }
    if (this.stepsDrawn < this.steps) {
      gl.bindBuffer(gl.ARRAY_BUFFER, t.way);
      gl.bufferSubData(gl.ARRAY_BUFFER, this.stepsDrawn * POINT_BYTES, this.way, this.stepsDrawn * 4, (this.steps - this.stepsDrawn) * 4);
      this.stepsDrawn = this.steps;
    }
    if (this.waiting.length) gl.bindBuffer(gl.ARRAY_BUFFER, t.live);
    for (const m of this.waiting) {
      this.level = level(m.gravity);
      if (!m.count) continue;
      if (this.next + m.count > CAPACITY) this.next = 0;
      const first = this.next;
      this.parts = this.parts.filter((p) => p.first >= first + m.count || first >= p.first + p.count);
      this.ring.set(m.points, first * POINT_BYTES);
      gl.bufferSubData(gl.ARRAY_BUFFER, first * POINT_BYTES, m.points);
      this.parts.push({ first, count: m.count, time: now });
      this.next += m.count;
    }
    this.waiting = [];
    this.parts = this.parts.filter((p) => now - p.time <= this.keepMs);
  }

  draw() {
    const { gl, things: t, canvas, showMap } = this;
    if (!t || gl.isContextLost()) return;
    const now = performance.now();
    this.upload(t, now);
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const place = showMap ? [this.pose[12], this.pose[13], this.pose[14]] : [0, 0, 0];
    const camera = cameraMatrix(this.turn, this.height, this.distance, place, this.aspect);

    gl.useProgram(t.points.program);
    gl.uniformMatrix4fv(t.points.at('camera'), false, camera);
    gl.uniformMatrix4fv(t.points.at('level'), false, showMap ? STILL : this.level);
    gl.uniform1f(t.points.at('middle'), place[2]);
    if (showMap) {
      gl.bindVertexArray(t.mapPoints);
      gl.uniform1f(t.points.at('fade'), 0.8);
      if (this.mapDrawn) gl.drawArrays(gl.POINTS, 0, this.mapDrawn);
    } else {
      gl.bindVertexArray(t.livePoints);
      for (const p of this.parts) {
        gl.uniform1f(t.points.at('fade'), 1 - 0.7 * (now - p.time) / this.keepMs);
        gl.drawArrays(gl.POINTS, p.first, p.count);
      }
    }

    gl.useProgram(t.lines.program);
    gl.uniformMatrix4fv(t.lines.at('camera'), false, camera);
    gl.uniform2f(t.lines.at('screen'), canvas.width, canvas.height);
    if (showMap) {
      gl.disable(gl.DEPTH_TEST); // way and scanner are always seen
      gl.uniformMatrix4fv(t.lines.at('level'), false, STILL);
      gl.uniform1f(t.lines.at('width'), 5);
      gl.bindVertexArray(t.wayLine);
      if (this.stepsDrawn > 1) gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.stepsDrawn - 1);
      if (this.marks.length) {
        gl.useProgram(t.points.program); // level is still that of the map
        gl.uniform1f(t.points.at('fade'), -MARK_SIZE * devicePixelRatio);
        gl.bindVertexArray(t.markPoints);
        gl.drawArrays(gl.POINTS, 0, this.marks.length / 4);
        gl.useProgram(t.lines.program);
      }
    }
    gl.uniformMatrix4fv(t.lines.at('level'), false, showMap ? this.pose : this.level);
    gl.uniform1f(t.lines.at('width'), 6);
    gl.bindVertexArray(t.marker);
    gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, 2);
    gl.enable(gl.DEPTH_TEST);
    gl.bindVertexArray(null);
    this.pictures++;
  }

  /** What is seen now, as a JPEG data URL; null when none can be made. */
  picture(): string | null {
    if (!this.things || this.gl.isContextLost()) return null;
    this.draw(); // the canvas can only be read in the task that has drawn it
    const small = document.createElement('canvas');
    [small.width, small.height] = pictureSize(this.canvas.width, this.canvas.height);
    const pen = small.getContext('2d');
    pen?.drawImage(this.canvas, 0, 0, small.width, small.height);
    const data = pen ? small.toDataURL('image/jpeg', 0.8) : '';
    this.request(); // for WebKit, see there
    return data.startsWith('data:image/jpeg') ? data : null;
  }
}
