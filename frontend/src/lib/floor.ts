// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
/** 사진 위의 점과 바닥의 cm를 오가며 안전 거리를 잰다. 서버의 backend/app/services/geometry.py와 같은 계산이다. */
import type { Point } from '../components/PointPicker';

export type Matrix = number[][];
export const MAX_MARGIN_CM = 1000; // 서버가 받는 가장 큰 값

function weight(m: Matrix, p: number[]) {
  return m[2][0] * p[0] + m[2][1] * p[1] + m[2][2];
}

function apply(m: Matrix, p: number[]): Point {
  const w = weight(m, p);
  return [(m[0][0] * p[0] + m[0][1] * p[1] + m[0][2]) / w, (m[1][0] * p[0] + m[1][1] * p[1] + m[1][2]) / w];
}

function invert(m: Matrix): Matrix {
  const [[a, b, c], [d, e, f], [g, h, i]] = m;
  const det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
  return [
    [e * i - f * h, c * h - b * i, b * f - c * e],
    [f * g - d * i, a * i - c * g, c * d - a * f],
    [d * h - e * g, b * g - a * h, a * e - b * d],
  ].map((row) => row.map((v) => v / det));
}

/** 바닥이 끝나는 선(지평선) 너머의 점은 바닥 자리로 바꿀 수 없다. */
function onFloor(m: Matrix, polygon: number[][], p: number[]) {
  return weight(m, p) * weight(m, polygon[0]) > 0;
}

function inside(p: number[], poly: number[][]) {
  let hit = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i], [xj, yj] = poly[j];
    if (yi > p[1] !== yj > p[1] && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) hit = !hit;
  }
  return hit;
}

/** 구역 선까지의 거리(cm). 안이면 +, 밖이면 -. */
function signedDistance(p: number[], poly: number[][]) {
  let best = Infinity;
  poly.forEach((a, i) => {
    const b = poly[(i + 1) % poly.length];
    const dx = b[0] - a[0], dy = b[1] - a[1];
    const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
    best = Math.min(best, Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy));
  });
  return inside(p, poly) ? best : -best;
}

/** 사진에서 누른 곳을 지나는 안전 거리(cm). inward면 구역 안쪽으로 잰다. 바닥이 아닌 곳을 누르면 null. */
export function marginAt(m: Matrix, polygon: number[][], p: number[], inward: boolean): number | null {
  if (!onFloor(m, polygon, p)) return null;
  const d = signedDistance(apply(m, p), polygon.map((q) => apply(m, q)));
  return Math.min(MAX_MARGIN_CM, Math.max(0, Math.round(inward ? d : -d)));
}

/** 구역에서 cm만큼 떨어진 선을 사진 위의 점으로. 안쪽으로 그릴 자리가 없으면 빈 목록. */
export function marginLine(m: Matrix, polygon: number[][], cm: number, inward: boolean): Point[] {
  if (cm <= 0) return [];
  const poly = polygon.map((q) => apply(m, q));
  const area = poly.reduce((s, a, i) => s + a[0] * poly[(i + 1) % poly.length][1] - poly[(i + 1) % poly.length][0] * a[1], 0);
  const out = (area > 0 ? 1 : -1) * (inward ? -1 : 1); // 변의 오른쪽(+) 또는 왼쪽(-)으로 민다
  const line: Point[] = [];
  poly.forEach((a, i) => {
    const b = poly[(i + 1) % poly.length];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
    const nx = (out * (b[1] - a[1])) / len, ny = (-out * (b[0] - a[0])) / len;
    // 변을 나눠 찍어야 서로 엇갈린 부분을 걸러도 모양이 남는다
    for (let s = 0; s <= 40; s++) line.push([a[0] + ((b[0] - a[0]) * s) / 40 + nx * cm, a[1] + ((b[1] - a[1]) * s) / 40 + ny * cm]);
    // 모서리는 둥글게 잇는다
    const c = poly[(i + 2) % poly.length];
    const len2 = Math.hypot(c[0] - b[0], c[1] - b[1]) || 1;
    const from = Math.atan2(ny, nx), to = Math.atan2((-out * (c[0] - b[0])) / len2, (out * (c[1] - b[1])) / len2);
    const turn = Math.atan2(Math.sin(to - from), Math.cos(to - from));
    for (let s = 1; s < 8; s++) line.push([b[0] + cm * Math.cos(from + (turn * s) / 8), b[1] + cm * Math.sin(from + (turn * s) / 8)]);
  });
  const back = invert(m), sign = weight(back, poly[0]);
  const kept = line.filter((p) => {
    const d = signedDistance(p, poly) * (inward ? 1 : -1);
    return d >= cm - 0.5 && weight(back, p) * sign > 0;
  });
  return kept.length < 3 ? [] : kept.map((p) => apply(back, p));
}
