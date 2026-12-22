import { MouseEvent, SyntheticEvent, useState } from 'react';
import { AuthImage } from './Common';

export type Point = [number, number];

/** 사진 위에 점을 찍는다. 좌표는 원본 사진의 픽셀이다. */
export default function PointPicker({ assetId, alt, points, onPoint }: { assetId?: string | null; alt: string; points: number[][]; onPoint?: (p: Point, size: { w: number; h: number }) => void }) {
  const [size, setSize] = useState({ w: 1280, h: 720 });

  function onLoad(e: SyntheticEvent) {
    const img = e.target as HTMLImageElement;
    if (img.naturalWidth) setSize({ w: img.naturalWidth, h: img.naturalHeight });
  }

  function onClick(e: MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    onPoint?.([Math.round(((e.clientX - rect.left) / rect.width) * size.w), Math.round(((e.clientY - rect.top) / rect.height) * size.h)], size);
  }

  if (!assetId) {
    return <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-8 text-center text-xs text-slate-600">이 카메라의 사진이 아직 없습니다. 먼저 사진 한 장을 점검하세요.</div>;
  }
  const r = size.w / 100;
  return (
    <div className="relative rounded-lg overflow-hidden border border-slate-300" onLoadCapture={onLoad}>
      <AuthImage assetId={assetId} alt={alt} className="w-full block" />
      <svg data-testid="point-picker" viewBox={`0 0 ${size.w} ${size.h}`} onClick={onClick} className={`absolute inset-0 w-full h-full ${onPoint ? 'cursor-crosshair' : ''}`}>
        {points.length >= 2 && <polygon points={points.map((p) => p.join(',')).join(' ')} fill="rgba(56,189,248,0.22)" stroke="#0ea5e9" strokeWidth={r / 3} />}
        {points.length <= 4 && points.map((p, i) => (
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
