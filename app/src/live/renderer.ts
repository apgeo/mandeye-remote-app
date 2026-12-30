// Draws the live points, or the map with the way walked. The same picture as LiveView.kt draws on Android.
import { arrowhead, heading } from './arrowhead.ts';
import { type Drawn, type Picked, VIEW_LIMITS, type ViewLimits } from './measuring.ts';
import { level, type LiveMessage, type MapMessage, type Matrix, POINT_BYTES, STILL } from './messages.ts';
import { choose, nextBudget, pick, project, type Tile, Tiles, Way } from './tiles.ts';

const CAPACITY = 300_000;
const WAY = 30_000;
const PLACE_BYTES = 16; // of ways, marks and what is measured: four floats
const QUIET_MS = 250;
const FINER = 4; // so many more points once nothing moves
const BEGIN = 500_000; // points in the first picture
const LOOK_MS = 4;
const MARK_SIZE = 16; // CSS pixels
const SCANNER_SIZE = 24; // from its middle to the tip
const PICTURE_SIDE = 800;
const PLACE = 0, BRIGHT = 1; // of points
const FROM = 0, TO = 1, CORNER = 2; // of lines

const VERTEX = `
  uniform mat4 camera, level;
  uniform vec3 corner; // of the cube, in cm
  uniform float fade, middle, stretch, larger;
  attribute vec3 place;
  attribute float bright;
  varying vec3 color;
  void main() {
    vec4 p = level * vec4((corner + place) * 0.01, 1.0);
    gl_Position = camera * p;
    gl_PointSize = fade < 0.0 ? -fade : clamp(22.0 / gl_Position.w, 2.0, 9.0) * larger; // below 0: a mark of that size
    float h = clamp(((p.z - middle) / stretch + 2.0) / 5.0, 0.0, 1.0); // 2 m below to 3 m above the scanner, more from far away
    vec3 c = h < 0.5 ? mix(vec3(0.15, 0.45, 1.0), vec3(0.2, 0.9, 0.55), h * 2.0) : mix(vec3(0.2, 0.9, 0.55), vec3(1.0, 0.8, 0.2), h * 2.0 - 1.0);
    color = fade < 0.0 ? bright > 1.5 ? vec3(1.0, 0.35, 0.95) : mix(vec3(1.0, 0.95, 0.0), vec3(1.0, 0.25, 0.2), bright) : c * (0.6 + 0.4 * min(1.0, bright * 3.0)) * fade;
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
  uniform vec3 color;
  void main() { gl_FragColor = vec4(color, 1.0); }`;

const FLAT_VERTEX = `
  attribute vec2 place; // on the screen, from -1 to 1
  void main() { gl_Position = vec4(place, 0.0, 1.0); }`;

type Program = { program: WebGLProgram; at: (name: string) => WebGLUniformLocation | null };
type Things = {
  points: Program; lines: Program; flat: Program; live: WebGLBuffer; way: WebGLBuffer; marks: WebGLBuffer; measured: WebGLBuffer; scanner: WebGLBuffer;
  livePoints: WebGLVertexArrayObject; markPoints: WebGLVertexArrayObject; wayLine: WebGLVertexArrayObject; marker: WebGLVertexArrayObject;
  measuredPoints: WebGLVertexArrayObject; measuredLine: WebGLVertexArrayObject;
  tiles: Map<Tile, { buffer: WebGLBuffer; points: WebGLVertexArrayObject; bytes: number }>;
};

function multiply(a: Matrix, b: Matrix): Matrix {
  const out = new Float32Array(16);
  for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) for (let k = 0; k < 4; k++) out[4 * c + r] += a[4 * k + r] * b[4 * c + k];
  return out;
}

/** Right, up and backward of a viewer who looks along x from behind and above; turn and height in degrees. */
export function axes(turn: number, height: number): [number[], number[], number[]] {
  const [a, h] = [turn * Math.PI / 180, height * Math.PI / 180];
  const [sinA, cosA, sinH, cosH] = [Math.sin(a), Math.cos(a), Math.sin(h), Math.cos(h)];
  return [[sinA, -cosA, 0], [sinH * cosA, sinH * sinA, cosH], [-cosH * cosA, -cosH * sinA, sinH]];
}

const halfHeight = (aspect: number) => Math.tan((aspect < 1 ? 70 : 50) * Math.PI / 360); // of the picture, at a distance of 1

/** Looks from `distance` behind and above the place (x, y, z). far: what is further away is not seen. */
export function cameraMatrix(turn: number, height: number, distance: number, [x, y, z]: number[], aspect: number, far = 400): Matrix {
  const [right, up, back] = axes(turn, height); // the rows of the rotation
  const eye = [x + distance * back[0], y + distance * back[1], z + distance * back[2]];
  const moved = (row: number[]) => -(row[0] * eye[0] + row[1] * eye[1] + row[2] * eye[2]);
  const view = new Float32Array([right[0], up[0], back[0], 0, right[1], up[1], back[1], 0, right[2], up[2], back[2], 0, moved(right), moved(up), moved(back), 1]);
  const near = 0.1;
  const f = 1 / halfHeight(aspect);
  return multiply(new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) / (near - far), -1, 0, 0, 2 * far * near / (near - far), 0]), view);
}

/** Marks for the buffers, in cm; a fourth value of 1 makes it red, for a problem. A mark with a value that is not a finite number is left out. */
export function markPlaces(marks: number[][]): Float32Array<ArrayBuffer> {
  return new Float32Array(marks.filter((m) => [0, 1, 2].every((i) => Number.isFinite(m[i]))).flatMap((m) => [m[0] * 100, m[1] * 100, m[2] * 100, m[3] ? 1 : 0]));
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
  /** Points of the map in the last picture. */
  drawn = 0;
  /** The number of the map, if the scanner tells it. */
  mapNumber: number | undefined;
  /** How far one can go away, in m: until all of the map is seen. */
  farthest = 80;
  /** Told when it changes. */
  onDrawn: ((d: Drawn) => void) | null = null;
  tap: ((x: number, y: number) => void) | null = null;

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
  private limits = VIEW_LIMITS;
  private tiles = new Tiles(VIEW_LIMITS.millions * 1e6);
  private pose = STILL;
  private heading: number[] | null = null;
  private way = new Way(WAY);
  private marks = new Float32Array(0);
  private measured = new Float32Array(0);

  private held: number[] | null = null; // the place in the middle, when it is not the scanner's
  private shifted = false;
  private reach = 0; // m from the middle to the end of the map
  private camera = STILL;
  private budget = BEGIN;
  private watched: ReturnType<typeof setTimeout> | undefined; // while the time of a picture is taken
  private told = '';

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
  get graphicsBytes() { return this.ring.length + this.tiles.count * POINT_BYTES + WAY * PLACE_BYTES; }

  dispose() {
    cancelAnimationFrame(this.frame);
    clearTimeout(this.repeat);
    clearTimeout(this.watched);
    this.canvas.removeEventListener('webglcontextlost', this.lost);
    this.canvas.removeEventListener('webglcontextrestored', this.restored);
    this.things = null;
    // Frees everything at once. Otherwise it stays until the garbage collection, and browsers allow only a few of these.
    this.gl.getExtension('WEBGL_lose_context')?.loseContext();
    this.ring = new Uint8Array(0);
    this.tiles = new Tiles(0);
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
    if (m.kind === 'new') {
      this.forget();
      if (m.map === undefined || m.map !== this.mapNumber) this.follow(); // the place in the middle was one of another map
      this.mapNumber = m.map ?? this.mapNumber;
    } else if (m.kind === 'points') this.tiles.add(m.points, m.place);
    else if (m.kind === 'thin') this.tiles.thin(m.step);
    else {
      this.pose = m.pose;
      this.way.add(m.pose[12] * 100, m.pose[13] * 100, m.pose[14] * 100, m.walked);
      this.request();
    }
  }

  setLimits(limits: ViewLimits) {
    this.limits = limits;
    this.tiles.most = limits.millions * 1e6;
    this.request();
  }

  /** While measuring, the picture must not walk along with the scanner. */
  hold(on: boolean) {
    if (on) this.held ??= this.scanner();
    else if (!this.shifted) this.held = null;
    this.request();
  }

  /** The scanner in the middle again. */
  follow() {
    this.shifted = false;
    this.held &&= this.tap ? this.scanner() : null;
    this.request();
  }

  shift(x: number, y: number) {
    if (!this.showMap) return;
    const [right, up] = axes(this.turn, this.height);
    const f = 2 * this.distance * halfHeight(this.aspect) / Math.max(1, this.canvas.clientHeight);
    this.held = (this.held ?? this.scanner()).map((v, i) => v + f * (y * up[i] - x * right[i]));
    this.shifted = true;
    this.request();
  }

  private scanner = () => [this.pose[12], this.pose[13], this.pose[14]];

  /** The point of the map, or the mark, that is seen at this place of the canvas, in CSS pixels. */
  pick(x: number, y: number): Picked | null {
    const [width, height, finger] = [this.canvas.clientWidth, this.canvas.clientHeight, this.limits.finger];
    const marks = Array.from({ length: this.marks.length / 4 }, (_, i) => [...this.marks.subarray(4 * i, 4 * i + 3)]);
    const off = marks.map((m) => {
      const [cx, cy, , w] = project(this.camera, m[0], m[1], m[2]);
      return w > 0 ? Math.hypot((cx / w + 1) * width / 2 - x, (1 - cy / w) * height / 2 - y) : Infinity;
    });
    const nearest = off.indexOf(Math.min(...off));
    const mark = off[nearest] <= MARK_SIZE ? marks[nearest] : null; // marks are seen through walls
    const at = mark ?? pick(this.tiles.all.values(), this.camera, x, y, width, height, finger);
    return at && { at: at.map((v) => v / 100), walked: this.way.walkedTo(at), mark: !!mark };
  }

  /** Places that are joined by a line, in m. */
  setMeasured(places: number[][]) {
    this.measured = new Float32Array(places.flatMap((p) => [p[0] * 100, p[1] * 100, p[2] * 100, 2]));
    this.fill(this.things?.measured, this.measured);
    this.request();
  }

  setMarks(marks: number[][]) {
    this.marks = markPlaces(marks);
    this.fill(this.things?.marks, this.marks);
    this.request();
  }

  /** None: when the graphics memory comes back. */
  private fill(buffer: WebGLBuffer | undefined, data: Float32Array<ArrayBuffer>) {
    if (!buffer) return;
    this.gl.bindBuffer(this.gl.ARRAY_BUFFER, buffer);
    this.gl.bufferData(this.gl.ARRAY_BUFFER, data, this.gl.DYNAMIC_DRAW);
  }

  private forget() {
    this.tiles = new Tiles(this.limits.millions * 1e6);
    this.way.clear();
    this.pose = STILL;
    this.heading = null;
    this.freeTiles();
  }

  private freeTiles() {
    for (const { buffer, points } of this.things?.tiles.values() ?? []) {
      this.gl.deleteBuffer(buffer);
      this.gl.deleteVertexArray(points);
    }
    this.things?.tiles.clear();
  }

  // --- drawing ---------------------------------------------------------------------------------------------------------

  /** Asks for a picture. Several requests before the next one make one picture. */
  request = () => {
    clearTimeout(this.repeat);
    this.frame ||= requestAnimationFrame(() => {
      this.frame = 0;
      this.draw();
      // When it becomes quiet, once more with more points. WebKit also needs it: it shows the last picture only when another one follows.
      this.repeat = setTimeout(() => this.draw(Math.min(FINER * this.budget, this.limits.most * 1000)), QUIET_MS);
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

  private pointsFrom(buffer: WebGLBuffer) {
    const { gl } = this;
    const array = gl.createVertexArray();
    gl.bindVertexArray(array);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(PLACE);
    gl.vertexAttribPointer(PLACE, 3, gl.SHORT, false, POINT_BYTES, 0);
    gl.enableVertexAttribArray(BRIGHT);
    gl.vertexAttribPointer(BRIGHT, 1, gl.UNSIGNED_BYTE, true, POINT_BYTES, 6);
    gl.bindVertexArray(null);
    return array;
  }

  /** What is new of a cube goes to the graphics memory when the cube is seen. */
  private uploadTile(t: Things, tile: Tile) {
    const { gl } = this;
    let kept = t.tiles.get(tile);
    const bytes = tile.data.byteLength;
    if (kept && kept.bytes === bytes && tile.sent === tile.count) return kept;
    if (!kept) {
      const buffer = gl.createBuffer();
      t.tiles.set(tile, kept = { buffer, points: this.pointsFrom(buffer), bytes: 0 });
    }
    const first = tile.settle();
    gl.bindBuffer(gl.ARRAY_BUFFER, kept.buffer);
    if (kept.bytes !== bytes) gl.bufferData(gl.ARRAY_BUFFER, tile.data, gl.DYNAMIC_DRAW);
    else gl.bufferSubData(gl.ARRAY_BUFFER, first * POINT_BYTES, tile.data, 4 * first, 4 * (tile.count - first));
    kept.bytes = bytes;
    return kept;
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
    const placesFrom = (buffer: WebGLBuffer) => array(() => {
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      gl.enableVertexAttribArray(PLACE);
      gl.vertexAttribPointer(PLACE, 3, gl.FLOAT, false, PLACE_BYTES, 0);
      gl.enableVertexAttribArray(BRIGHT);
      gl.vertexAttribPointer(BRIGHT, 1, gl.FLOAT, false, PLACE_BYTES, 12);
    });
    const corners = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, corners);
    gl.bufferData(gl.ARRAY_BUFFER, new Int8Array([0, -1, 0, 1, 1, -1, 1, 1]), gl.STATIC_DRAW);
    const linesFrom = (buffer: WebGLBuffer, step: number) => array(() => { // one strip for every two neighbouring points
      gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
      for (const [place, offset] of [[FROM, 0], [TO, PLACE_BYTES]]) {
        gl.enableVertexAttribArray(place);
        gl.vertexAttribPointer(place, 3, gl.FLOAT, false, step, offset);
        gl.vertexAttribDivisor(place, 1);
      }
      gl.bindBuffer(gl.ARRAY_BUFFER, corners);
      gl.enableVertexAttribArray(CORNER);
      gl.vertexAttribPointer(CORNER, 2, gl.BYTE, false, 2, 0);
    });
    const [live, way, marks, measured, scanner] = Array.from({ length: 5 }, () => gl.createBuffer());
    this.size(live, CAPACITY * POINT_BYTES);
    if (this.parts.length) gl.bufferSubData(gl.ARRAY_BUFFER, 0, this.ring);
    this.size(way, WAY * PLACE_BYTES);
    this.fill(marks, this.marks);
    this.fill(measured, this.measured);
    this.way.sent = 0;
    this.things = {
      points: this.program(VERTEX, FRAGMENT, { place: PLACE, bright: BRIGHT }),
      lines: this.program(LINE_VERTEX, LINE_FRAGMENT, { from: FROM, to: TO, corner: CORNER }),
      flat: this.program(FLAT_VERTEX, LINE_FRAGMENT, { place: PLACE }),
      live, way, marks, measured, scanner, livePoints: this.pointsFrom(live), markPoints: placesFrom(marks), wayLine: linesFrom(way, PLACE_BYTES), marker: array(() => {
        gl.bindBuffer(gl.ARRAY_BUFFER, scanner);
        gl.enableVertexAttribArray(PLACE);
        gl.vertexAttribPointer(PLACE, 2, gl.FLOAT, false, 0, 0);
      }),
      measuredPoints: placesFrom(measured), measuredLine: linesFrom(measured, PLACE_BYTES), tiles: new Map(),
    };
    gl.clearColor(0.063, 0.078, 0.094, 1);
    gl.enable(gl.DEPTH_TEST);
  }

  /** Copies what is new into the graphics memory. */
  private upload(t: Things, now: number) {
    const { gl } = this;
    const { way } = this;
    if (way.sent < way.steps) {
      gl.bindBuffer(gl.ARRAY_BUFFER, t.way);
      gl.bufferSubData(gl.ARRAY_BUFFER, way.sent * PLACE_BYTES, way.data, way.sent * 4, (way.steps - way.sent) * 4);
      way.sent = way.steps;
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

  /** The scanner itself */
  private drawScanner(t: Things, camera: Matrix) {
    const { gl, canvas, showMap } = this;
    const pose = showMap ? this.pose : this.level;
    this.heading = heading(pose, this.heading);
    const [x, y, , w] = project(camera, ...(showMap ? this.scanner().map((v) => 100 * v) : [0, 0, 0]) as [number, number, number]);
    if (w < 0.1) return; // behind the viewer
    const flat = arrowhead(this.heading, this.turn, this.height, SCANNER_SIZE * devicePixelRatio);
    this.fill(t.scanner, flat.map((v, i) => (i % 2 ? y / w + 2 * v / canvas.height : x / w + 2 * v / canvas.width)));
    gl.useProgram(t.flat.program);
    gl.bindVertexArray(t.marker);
    gl.uniform3f(t.flat.at('color'), 0.04, 0.03, 0.02);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
    gl.uniform3f(t.flat.at('color'), 1, 0.48, 0);
    gl.drawArrays(gl.TRIANGLES, 6, 6);
  }

  /** @param finer so many points instead of what the time for a picture allows */
  draw(finer?: number) {
    const { gl, things: t, canvas, showMap } = this;
    if (!t || gl.isContextLost()) return;
    const now = performance.now();
    this.upload(t, now);
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    const place = showMap ? this.held ?? this.scanner() : [0, 0, 0];
    this.reach = showMap ? this.tiles.reach(place.map((v) => v * 100)) / 100 : 0;
    this.farthest = Math.max(80, 2 * this.reach);
    const camera = cameraMatrix(this.turn, this.height, this.distance, place, this.aspect, Math.max(400, this.distance + this.reach));
    this.camera = camera;
    let drawn = 0;

    gl.useProgram(t.points.program);
    gl.uniformMatrix4fv(t.points.at('camera'), false, camera);
    gl.uniformMatrix4fv(t.points.at('level'), false, showMap ? STILL : this.level);
    gl.uniform1f(t.points.at('middle'), place[2]);
    gl.uniform1f(t.points.at('stretch'), Math.max(1, this.distance / 20));
    gl.uniform1f(t.points.at('larger'), 1);
    gl.uniform3f(t.points.at('corner'), 0, 0, 0);
    if (showMap) {
      gl.uniform1f(t.points.at('fade'), 0.8);
      const [, , back] = axes(this.turn, this.height);
      const { chosen, inView } = choose(this.tiles.all.values(), camera, place.map((v, i) => 100 * (v + this.distance * back[i])), finer ?? this.budget);
      const arrays = chosen.map(({ tile }) => this.uploadTile(t, tile).points); // all before the first is drawn: that is cheaper for the chip
      for (const [i, { tile, take }] of chosen.entries()) {
        gl.bindVertexArray(arrays[i]);
        gl.uniform3f(t.points.at('corner'), tile.corner[0], tile.corner[1], tile.corner[2]);
        gl.uniform1f(t.points.at('larger'), Math.min(2, Math.sqrt(tile.count * 2 ** this.tiles.step / take))); // so that the walls stay closed
        const old = Math.round(take * tile.sorted / tile.count);
        if (old) gl.drawArrays(gl.POINTS, 0, old);
        if (take > old) gl.drawArrays(gl.POINTS, tile.sorted, take - old);
        drawn += take;
      }
      gl.uniform1f(t.points.at('larger'), 1);
      gl.uniform3f(t.points.at('corner'), 0, 0, 0);
      this.tell({ share: inView ? Math.ceil(20 * drawn / inView) / 20 : 1, step: this.tiles.step, away: !!this.held && Math.hypot(...this.scanner().map((v, i) => v - place[i])) > 1 });
    } else {
      gl.bindVertexArray(t.livePoints);
      for (const p of this.parts) {
        gl.uniform1f(t.points.at('fade'), 1 - 0.7 * (now - p.time) / this.keepMs);
        gl.drawArrays(gl.POINTS, p.first, p.count);
      }
    }

    gl.disable(gl.DEPTH_TEST); // way and scanner are always seen
    if (showMap) {
      gl.useProgram(t.lines.program);
      gl.uniformMatrix4fv(t.lines.at('camera'), false, camera);
      gl.uniform2f(t.lines.at('screen'), canvas.width, canvas.height);
      gl.uniformMatrix4fv(t.lines.at('level'), false, STILL);
      gl.uniform1f(t.lines.at('width'), 5);
      gl.uniform3f(t.lines.at('color'), 1, 1, 1);
      gl.bindVertexArray(t.wayLine);
      if (this.way.steps > 1) gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, this.way.steps - 1);
      const measured = this.measured.length / 4;
      if (measured > 1) {
        gl.uniform3f(t.lines.at('color'), 1, 0.35, 0.95);
        gl.uniform1f(t.lines.at('width'), 3 * devicePixelRatio);
        gl.bindVertexArray(t.measuredLine);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, measured - 1);
      }
      gl.useProgram(t.points.program); // level is still that of the map
      gl.uniform1f(t.points.at('fade'), -MARK_SIZE * devicePixelRatio);
      for (const [array, count] of [[t.markPoints, this.marks.length / 4], [t.measuredPoints, measured]] as const) {
        gl.bindVertexArray(array);
        if (count) gl.drawArrays(gl.POINTS, 0, count);
      }
    }
    this.drawScanner(t, camera);
    gl.enable(gl.DEPTH_TEST);
    gl.bindVertexArray(null);
    this.pictures++;
    this.drawn = drawn;
    if (drawn && !finer) this.watch(now, drawn);
  }

  private tell(d: Drawn) {
    const text = JSON.stringify(d);
    if (text === this.told) return;
    this.told = text;
    this.onDrawn?.(d);
  }

  /** Measures how long the graphics chip needs for the picture that began then, and adapts the number of points. */
  private watch(begin: number, drawn: number) {
    const { gl } = this;
    if (this.watched !== undefined) return; // one at a time
    const done = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
    gl.flush();
    const look = () => {
      this.watched = undefined;
      const ms = performance.now() - begin;
      if (!done || gl.isContextLost()) return;
      if (gl.getSyncParameter(done, gl.SYNC_STATUS) !== gl.SIGNALED && ms < 2000) {
        this.watched = setTimeout(look, LOOK_MS);
        return;
      }
      gl.deleteSync(done);
      this.budget = nextBudget(this.budget, drawn, ms, 1000 / this.limits.pictures, this.limits.least * 1000, this.limits.most * 1000);
    };
    this.watched = setTimeout(look, 0);
  }

  /** What is seen now, as a JPEG data URL; null when none can be made. */
  picture(): string | null {
    if (!this.things || this.gl.isContextLost()) return null;
    this.draw(this.limits.most * 1000); // the canvas can only be read in the task that has drawn it
    const small = document.createElement('canvas');
    [small.width, small.height] = pictureSize(this.canvas.width, this.canvas.height);
    const pen = small.getContext('2d');
    pen?.drawImage(this.canvas, 0, 0, small.width, small.height);
    const data = pen ? small.toDataURL('image/jpeg', 0.8) : '';
    this.request(); // for WebKit, see there
    return data.startsWith('data:image/jpeg') ? data : null;
  }
}
