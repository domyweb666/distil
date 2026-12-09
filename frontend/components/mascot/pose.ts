/**
 * 筍子火柴人：姿勢計算與繪製（純計算，不碰 DOM）。
 *
 * 身體是八個關節角度（0° 垂直向下，正值往畫面右邊轉；肘、膝是相對上一節的角度），
 * 頭套是一張可替換的圖。每個動作只是角度隨時間變化的一組數值。
 * 四肢用 currentColor，跟著文字色走，深淺色主題都看得到。
 */

export type MascotAction =
  | "idle" | "wave" | "point" | "think" | "cheer" | "bigcheer"
  | "shrug" | "oops" | "focus" | "please" | "bow" | "sleep";
export type PointDir = "up" | "right" | "down" | "left";
type Mouth = "smile" | "open" | "wavy" | "o" | "flat";

export interface Pose {
  rx: number; ry: number; lean: number; head: number; hy: number; sh: number;
  lS: number; lE: number; rS: number; rE: number;
  lH: number; lK: number; rH: number; rK: number;
  eyeH: number; lookX: number; lookY: number; brow: number; browY: number; squash: number;
  tl: number; hs: number; sx: number;
  mouth: Mouth; happy: number; bubble: number; zzz: number; sweat: number; spark: number; t: number;
}

const RIG = { hipX: 160, hipY: 260, ground: 380, thigh: 62, shin: 62, torso: 78, shoulderDrop: 12, shoulderHalf: 6, upper: 44, fore: 44 };

/** 畫布：寬 240、高 440，人站在中間。 */
export const VIEW_BOX = "40 -40 240 440";
export const VIEW_RATIO = 240 / 440;

const FACE_INK = "#2b2329";

export function basePose(): Pose {
  return {
    rx: 0, ry: 0, lean: 0, head: 0, hy: 0, sh: 0,
    lS: -38, lE: 143, rS: 38, rE: -143,
    lH: -14, lK: 0, rH: 14, rK: 0,
    eyeH: 12, lookX: 0, lookY: 0, brow: 2, browY: 0, squash: 0,
    tl: 1, hs: 1, sx: 1,
    mouth: "smile", happy: 0, bubble: 0, zzz: 0, sweat: 0, spark: 0, t: 0,
  };
}

function ss(a: number, b: number, x: number) {
  const k = Math.max(0, Math.min(1, (x - a) / (b - a)));
  return k * k * (3 - 2 * k);
}

const ANIMS: Record<MascotAction, (t: number, d: PointDir) => Partial<Pose>> = {
  idle: (t) => {
    const b = Math.sin(t * 2.2), tb = t % 3.6;
    return { sh: -1.2 * b, hy: -1.2 * b, lean: 1.4 * Math.sin(t * 1.1), head: 1.5 * Math.sin(t * 0.9), eyeH: tb > 3.46 ? 1.5 : 12 };
  },
  wave: (t) => ({
    rS: 110, rE: 40 + 22 * Math.sin(t * 9), lS: -16, lE: -6,
    head: 5 + 2 * Math.sin(t * 4.5), lean: 2, brow: 5, browY: -1, mouth: "smile", hy: -1 * Math.sin(t * 4.5),
  }),
  point: (t, d) => {
    const k = Math.sin(t * 5);
    if (d === "right") return { brow: 4, rS: 92, rE: 0, lS: -40, lE: 100, lean: 3 + 1.5 * k, head: 3, lookX: 3 };
    if (d === "left") return { brow: 4, lS: -92, lE: 0, rS: 40, rE: -100, lean: -3 - 1.5 * k, head: -3, lookX: -3 };
    if (d === "up") return { brow: 4, rS: 105, rE: 62, lS: -40, lE: 100, hy: -1.5 * k, sh: -1.5 * k, head: -4, lookY: -3, lookX: 1 };
    return { brow: 4, rS: 30, rE: 8, lS: -40, lE: 100, lean: 2, head: 9 + 1.5 * k, lookY: 3.5, lookX: 2 };
  },
  think: (t) => ({
    rS: 42, rE: 165, lS: -30, lE: 120, head: -8 + 1.5 * Math.sin(t * 1.6), lean: -1.5,
    lookX: -2, lookY: -3, brow: 3, browY: -2, bubble: 1, mouth: "flat",
  }),
  cheer: (t) => {
    const P = 0.72, p = (t % P) / P, h = p < 0.8 ? Math.sin(Math.PI * p / 0.8) : 0,
      s = p >= 0.8 ? Math.sin(Math.PI * (p - 0.8) / 0.2) : 0, w = Math.sin(t * 15);
    return {
      ry: -34 * h, squash: 0.07 * s, lS: -105, lE: -62 - 8 * w, rS: 105, rE: 62 + 8 * w,
      lH: -14 - 12 * h, lK: 34 * h, rH: 14 + 12 * h, rK: -34 * h,
      brow: -4, browY: -3, happy: 1, mouth: "open", head: 3 * w * 0.3,
    };
  },
  shrug: (t) => {
    const c = t % 2.4, u = ss(0, 0.3, c) * (1 - ss(1.5, 1.9, c));
    return {
      sh: -6 * u, lS: -16 - 14 * u, lE: -6 - 82 * u, rS: 16 + 14 * u, rE: 6 + 82 * u,
      head: 8 * u, brow: 2 - 12 * u, browY: -3 * u, mouth: u > 0.4 ? "wavy" : "smile", lookY: -1 * u,
    };
  },
  oops: (t) => ({
    rS: 112, rE: 45 + 7 * Math.sin(t * 12), lS: -16, lE: -6, head: 9, lean: 2,
    brow: -12, browY: -1, lookY: 3, lookX: -1, mouth: "wavy", sweat: 1,
  }),
  bigcheer: (t) => {
    const P = 1.15, p = (t % P) / P, air = p < 0.72, q = p / 0.72, h = air ? Math.sin(Math.PI * q) : 0,
      s = air ? 0 : Math.sin(Math.PI * (p - 0.72) / 0.28), w = Math.sin(t * 18);
    return {
      ry: -54 * h, squash: 0.09 * s, sx: air ? Math.cos(2 * Math.PI * q) : 1,
      lS: -112, lE: -58 - 12 * w, rS: 112, rE: 58 + 12 * w,
      lH: -14 - 16 * h, lK: 44 * h, rH: 14 + 16 * h, rK: -44 * h,
      brow: -6, browY: -4, happy: 1, mouth: "open", spark: 1,
    };
  },
  focus: (t) => {
    const k = Math.sin(t * 13), b = Math.sin(t * 1.8);
    return {
      ry: 98, lH: -75, lK: 160, rH: 75, rK: -160, tl: 0.92,
      lS: -26, lE: 58 + 7 * k, rS: 26, rE: -58 + 7 * Math.sin(t * 13 + 1.4),
      head: 4 + 1.2 * b, hy: 2, lookY: 4, eyeH: t % 4.2 > 4.05 ? 1.5 : 9, brow: 10, browY: 1, mouth: "flat",
    };
  },
  please: (t) => {
    const k = Math.sin(t * 7);
    return {
      lS: -50, lE: 167, rS: 50, rE: -167, sh: -2 - 1.5 * k, hy: -1.5 * k, head: 7 + 1.5 * k, lean: 1,
      brow: -15, browY: -2, eyeH: 13, lookY: -1.5, mouth: "o",
    };
  },
  bow: (t) => {
    const c = t % 2.6, u = ss(0, 0.45, c) * (1 - ss(1.5, 2.0, c));
    return {
      lS: -12, lE: -4, rS: 12, rE: 4, tl: 1 - 0.3 * u, hs: 1 - 0.14 * u, hy: 8 * u, lookY: 6 * u,
      eyeH: 12 - 10.5 * ss(0.4, 0.8, u), brow: 2, browY: 2 * u,
    };
  },
  sleep: (t) => {
    const n = Math.sin(t * 1.4);
    return { head: 13 + 3 * n, lean: 3 + 0.8 * n, hy: 1, eyeH: 1.5, brow: 0, browY: 2, mouth: "o", zzz: 1, sh: -1 * n };
  },
};

export function poseAt(name: MascotAction, t: number, dir: PointDir): Pose {
  return { ...basePose(), ...ANIMS[name](t, dir), t };
}

export function blend(a: Pose, b: Pose, k: number): Pose {
  const o: Record<string, unknown> = {};
  for (const key of Object.keys(b) as (keyof Pose)[]) {
    const av = a[key], bv = b[key];
    o[key] = typeof av === "number" && typeof bv === "number" ? av + (bv - av) * k : k < 0.5 ? av : bv;
  }
  o.t = b.t;
  return o as unknown as Pose;
}

type Pt = [number, number];
const dirv = (a: number): Pt => { const r = a * Math.PI / 180; return [Math.sin(r), Math.cos(r)]; };
const f = (n: number) => Math.round(n * 10) / 10;
const add = (p: Pt, v: Pt, l: number): Pt => [p[0] + v[0] * l, p[1] + v[1] * l];
const seg = (a: Pt, b: Pt, w: number) =>
  `<line x1="${f(a[0])}" y1="${f(a[1])}" x2="${f(b[0])}" y2="${f(b[1])}" stroke="currentColor" stroke-width="${w}" stroke-linecap="round"/>`;
const ACCENT = 'style="fill:var(--ap-accent)"';

/** 筍子的顏色讀 CSS 變數（app/styles/shell.css 的 --sj-mascot-*），深色主題跟著換；
 *  後面的色碼是變數讀不到時的退路。SVG 屬性不吃 var()，所以一律寫成 style。 */
const C = {
  shell: "var(--sj-mascot-shell, #c8a368)",
  tip: "var(--sj-mascot-tip, #7fae4a)",
  line: "var(--sj-mascot-line, #8f6c3a)",
  tipLine: "var(--sj-mascot-tip-line, #5f8a34)",
  rim: "var(--sj-mascot-rim, #7a5a2e)",
};
const fill = (c: string) => `style="fill:${c}"`;
const stroke = (c: string) => `style="stroke:${c}"`;

/** 頭套：筍子。原點在脖子，臉的圓心在 (0,-46)。換 app 時只換這個函式的前半段。 */
function headSVG(p: Pose): string {
  let s = "";
  const ex = p.lookX, ey = p.lookY;
  // 筍身（筍殼）
  s += `<path d="M-45,-34 C-52,-74 -30,-118 4,-156 C32,-118 52,-74 45,-34 C41,-2 -41,-2 -45,-34 Z" ${fill(C.shell)}/>`;
  // 筍尖（綠）
  s += `<path d="M-19,-122 C-10,-136 -3,-147 4,-156 C10,-147 16,-136 23,-122 C10,-130 -6,-130 -19,-122 Z" ${fill(C.tip)}/>`;
  // 筍殼一片一片的交疊線
  s += `<path d="M-44,-76 C-22,-88 6,-94 30,-110" fill="none" ${stroke(C.line)} stroke-width="3.2" stroke-linecap="round"/>`;
  s += `<path d="M46,-66 C26,-82 4,-92 -26,-110" fill="none" ${stroke(C.line)} stroke-width="3.2" stroke-linecap="round"/>`;
  s += `<path d="M-14,-128 C-4,-124 10,-124 19,-128" fill="none" ${stroke(C.tipLine)} stroke-width="2.6" stroke-linecap="round"/>`;
  // 臉
  s += `<circle cx="0" cy="-46" r="33" ${fill(C.rim)}/>`;
  s += `<circle cx="0" cy="-46" r="30" fill="#fbfaf7" stroke="${FACE_INK}" stroke-width="3"/>`;
  for (let i = 0; i < 2; i++) {
    const sx = i ? 1 : -1;
    const cx = sx * 11 + ex, cy = -48 + ey;
    if (p.happy > 0.5) {
      s += `<path d="M${f(cx - 5)},${f(cy + 3)} Q${f(cx)},${f(cy - 6)} ${f(cx + 5)},${f(cy + 3)}" fill="none" stroke="${FACE_INK}" stroke-width="3.6" stroke-linecap="round"/>`;
    } else {
      const h = Math.max(1.5, p.eyeH);
      s += `<rect x="${f(cx - 2.3)}" y="${f(cy - h / 2)}" width="4.6" height="${f(h)}" rx="2.3" fill="${FACE_INK}"/>`;
    }
    const bx = sx * 12 + ex * 0.5, by = -61 + p.browY + ey * 0.5, br = p.brow * Math.PI / 180,
      c = 8 * Math.cos(br), sn = 8 * Math.sin(br);
    s += `<line x1="${f(bx - sx * c)}" y1="${f(by + sn)}" x2="${f(bx + sx * c)}" y2="${f(by - sn)}" stroke="${FACE_INK}" stroke-width="3.4" stroke-linecap="round"/>`;
  }
  const mx = ex * 0.5, my = -30 + ey * 0.5;
  if (p.mouth === "smile") s += `<path d="M${f(mx - 6)},${f(my - 1)} Q${f(mx)},${f(my + 5)} ${f(mx + 6)},${f(my - 1)}" fill="none" stroke="${FACE_INK}" stroke-width="3" stroke-linecap="round"/>`;
  else if (p.mouth === "open") s += `<path d="M${f(mx - 7)},${f(my - 2)} Q${f(mx)},${f(my + 10)} ${f(mx + 7)},${f(my - 2)} Z" fill="${FACE_INK}"/>`;
  else if (p.mouth === "wavy") s += `<path d="M${f(mx - 7)},${f(my)} q3.5,-4 7,0 t7,0" fill="none" stroke="${FACE_INK}" stroke-width="3" stroke-linecap="round"/>`;
  else if (p.mouth === "o") s += `<circle cx="${f(mx)}" cy="${f(my)}" r="2.6" fill="none" stroke="${FACE_INK}" stroke-width="2.6"/>`;
  else s += `<line x1="${f(mx - 5)}" y1="${f(my)}" x2="${f(mx + 5)}" y2="${f(my)}" stroke="${FACE_INK}" stroke-width="3" stroke-linecap="round"/>`;
  if (p.sweat > 0.5) {
    const d = (p.t * 0.9) % 1;
    s += `<path d="M-21,${f(-66 + d * 6)} q-4,7 0,9 q4,-2 0,-9 Z" fill="#7ec3ea" opacity="${f(1 - d * 0.6)}"/>`;
  }
  return s;
}

/** 回傳 <g> 內層的 SVG 字串。內容全由數字算出，沒有外部輸入。 */
export function renderChar(p: Pose): string {
  const R = RIG;
  let s = "";
  const hip: Pt = [R.hipX + p.rx, R.hipY + p.ry];
  const up = dirv(180 - p.lean);
  const TL = R.torso * p.tl;
  const neck = add(hip, up, TL);
  const sho = add(hip, up, TL - R.shoulderDrop); sho[1] += p.sh;
  const lift = Math.max(0, -p.ry / 40);
  s += `<ellipse cx="${f(R.hipX + p.rx)}" cy="${R.ground + 7}" rx="${f(62 * (1 - lift * 0.35))}" ry="${f(8 * (1 - lift * 0.35))}" fill="currentColor" opacity="${f(0.14 * (1 - lift * 0.5))}"/>`;
  s += `<g transform="translate(${R.hipX},${R.ground}) scale(${f(p.sx * (1 + p.squash * 0.6) * 100) / 100},${f((1 - p.squash) * 100) / 100}) translate(${-R.hipX},${-R.ground})">`;
  const legs: [number, number, number][] = [[p.lH, p.lK, -1], [p.rH, p.rK, 1]];
  for (const [h, k, side] of legs) {
    const kn = add(hip, dirv(h), R.thigh), an = add(kn, dirv(h + k), R.shin);
    s += seg(hip, kn, 9) + seg(kn, an, 9) + seg(an, [an[0] + side * 12, an[1] + 1], 9);
  }
  s += seg(hip, [neck[0], neck[1] + p.sh * 0.5], 9);
  s += `<g transform="translate(${f(neck[0])},${f(neck[1] + p.hy + p.sh * 0.5)}) rotate(${f(p.head + p.lean)}) scale(1,${f(p.hs * 100) / 100})">${headSVG(p)}</g>`;
  const arms: [number, number][] = [[p.lS, p.lE], [p.rS, p.rE]];
  arms.forEach(([sA, eA], i) => {
    const so: Pt = [sho[0] + (i ? R.shoulderHalf : -R.shoulderHalf), sho[1]],
      el = add(so, dirv(sA), R.upper), ha = add(el, dirv(sA + eA), R.fore);
    s += seg(so, el, 8.5) + seg(el, ha, 8.5);
  });
  if (p.bubble > 0.5) {
    const dots = [[-50, -104, 4], [-60, -122, 5.5], [-72, -144, 7.5]];
    dots.forEach((d, i) => {
      const o = 0.35 + 0.65 * Math.max(0, Math.sin(p.t * 3 - i * 0.9));
      s += `<circle cx="${f(neck[0] + d[0])}" cy="${f(neck[1] + d[1])}" r="${d[2]}" ${ACCENT} opacity="${f(o)}"/>`;
    });
  }
  if (p.zzz > 0.5) {
    for (let i = 0; i < 3; i++) {
      const ph = ((p.t * 0.45) + i / 3) % 1;
      s += `<text x="${f(neck[0] + 56 + ph * 28)}" y="${f(neck[1] - 120 - ph * 52)}" font-family="system-ui,sans-serif" font-weight="800" font-size="${f(11 + ph * 12)}" ${ACCENT} opacity="${f(Math.sin(Math.PI * ph))}">Z</text>`;
    }
  }
  s += "</g>";
  if (p.spark > 0.5) {
    const sp: [number, number, string][] = [[66, 60, "#e9b93a"], [254, 84, C.tip], [58, 170, C.shell], [262, 190, "#e9b93a"], [84, -8, C.tip], [238, -14, C.shell]];
    sp.forEach(([x, y, color], i) => {
      const a = 0.5 + 0.5 * Math.sin(p.t * 6 + i * 1.7), r = 4 + 7 * a, q = r * 0.28;
      s += `<path transform="translate(${x},${y}) rotate(${f(p.t * 60 + i * 30)})" d="M0,${f(-r)} L${f(q)},${f(-q)} L${f(r)},0 L${f(q)},${f(q)} L0,${f(r)} L${f(-q)},${f(q)} L${f(-r)},0 L${f(-q)},${f(-q)} Z" ${fill(color)} opacity="${f(0.35 + 0.65 * a)}"/>`;
    });
  }
  return s;
}
