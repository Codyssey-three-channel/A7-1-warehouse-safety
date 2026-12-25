// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { MouseEvent, SyntheticEvent, useRef, useState } from 'react';
import { AuthImage } from './Common';

export type Point = [number, number];

/** 사진 위에 점을 찍는다. 좌표는 원본 사진의 픽셀이다. onMove를 주면 찍힌 점을 끌어 옮기고, onDraw를 주면 누른 채 끄는 자리를 알려 준다. line은 빨간 점선이다. */
export default function PointPicker({ assetId, alt, points, line = [], onPoint, onMove, onDraw }: { assetId?: string | null; alt: string; points: number[][]; line?: number[][]; onDraw?: (p: Point) => void; onPoint?: (p: Point) => void; onMove?: (index: number, p: Point) => void }) {
  const [size, setSize] = useState({ w: 1280, h: 720 });
  const held = useRef<number | null>(null);
  const dragged = useRef(false);
  const drawing = useRef(false);

  function onLoad(e: SyntheticEvent) {
    const img = e.target as HTMLImageElement;
    if (img.naturalWidth) setSize({ w: img.naturalWidth, h: img.naturalHeight });
  }

  function at(e: MouseEvent<SVGSVGElement>): Point {
    const rect = e.currentTarget.getBoundingClientRect();
    const inside = (v: number, max: number) => Math.min(max, Math.max(0, Math.round(v * max)));
    return [inside((e.clientX - rect.left) / rect.width, size.w), inside((e.clientY - rect.top) / rect.height, size.h)];
  }

  function onClick(e: MouseEvent<SVGSVGElement>) {
    if (dragged.current) dragged.current = false; // 점을 끌어다 놓은 것은 새로 찍은 것이 아니다
    else onPoint?.(at(e));
  }

  function onPointerMove(e: MouseEvent<SVGSVGElement>) {
    if (held.current !== null) onMove?.(held.current, at(e));
    if (drawing.current) onDraw?.(at(e));
  }

  function release() {
    held.current = null;
    drawing.current = false;
  }

  if (!assetId) {
    return <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-8 text-center text-xs text-slate-600">이 카메라의 사진이 아직 없습니다. 먼저 사진 한 장을 점검하세요.</div>;
  }
  const r = size.w / 100;
  return (
    <div className="relative rounded-lg overflow-hidden border border-slate-300" onLoadCapture={onLoad}>
      <AuthImage assetId={assetId} alt={alt} className="w-full block" />
      <svg data-testid="point-picker" viewBox={`0 0 ${size.w} ${size.h}`} onClick={onClick} onPointerDown={(e) => { dragged.current = false; if (onDraw) { drawing.current = true; onDraw(at(e)); } }} onPointerMove={onPointerMove} onPointerUp={release} onPointerLeave={release} className={`absolute inset-0 w-full h-full ${onDraw ? 'touch-none' : ''} ${onPoint || onDraw ? 'cursor-crosshair' : ''}`}>
        {points.length >= 2 && <polygon points={points.map((p) => p.join(',')).join(' ')} fill="rgba(56,189,248,0.22)" stroke="#0ea5e9" strokeWidth={r / 3} />}
        {line.length >= 3 && <polygon data-testid="safety-line" points={line.map((p) => p.join(',')).join(' ')} fill="none" stroke="#dc2626" strokeWidth={r / 3} strokeDasharray={`${r} ${r / 2}`} />}
        {onMove && points.map((p, i) => (
          <circle key={i} data-testid={`handle-${i}`} cx={p[0]} cy={p[1]} r={r * 0.6} fill="#fff" stroke="#0284c7" strokeWidth={r / 4} className="cursor-move touch-none"
            onPointerDown={(e) => { e.stopPropagation(); held.current = i; dragged.current = true; }} />
        ))}
        {!onMove && points.length <= 4 && points.map((p, i) => (
          <g key={i}>
            <circle cx={p[0]} cy={p[1]} r={r} fill="#0284c7" stroke="#fff" strokeWidth={r / 4} />
            <text x={p[0] + r * 1.3} y={p[1] + r / 2} fill="#fff" fontSize={r * 1.7} fontWeight="bold">{i + 1}</text>
          </g>
        ))}
      </svg>
    </div>
  );
}

/** 네 점을 채운 뒤 다시 누르면 처음부터 찍는다. */
export function addPoint(points: Point[], p: Point): Point[] {
  return points.length >= 4 ? [p] : [...points, p];
}
