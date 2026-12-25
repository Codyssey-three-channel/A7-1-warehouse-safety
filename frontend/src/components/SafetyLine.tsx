// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { useMemo, useState } from 'react';
import { marginAt, marginLine, Matrix } from '../lib/floor';
import PointPicker from './PointPicker';

export interface FloorPhoto {
  assetId?: string | null;
  polygon: number[][];
  matrix?: Matrix | null;
}

/** 안전 거리를 사진 위에 그려서 정한다. 끄는 곳을 지나는 선의 거리를 cm로 바꿔 넣는다 (B5). */
export default function SafetyLine({ photo, inward, cm, onCm, open: opened = false }: { photo: FloorPhoto; inward: boolean; cm: string; onCm: (v: string) => void; open?: boolean }) {
  const [open, setOpen] = useState(opened);
  const { assetId, polygon, matrix } = photo;
  const ready = !!matrix && polygon.length >= 3;
  const line = useMemo(() => (ready && Number(cm) > 0 ? marginLine(matrix!, polygon, Number(cm), inward) : []), [matrix, polygon, cm, inward, ready]);
  if (!matrix) return <p className="text-slate-600">바닥 거리 보정을 하면 안전 거리를 사진에서 그려서 정할 수 있습니다.</p>;
  if (!open) return <button type="button" onClick={() => setOpen(true)} className="w-full rounded border border-slate-300 py-1 font-semibold">안전 거리를 사진에서 그리기</button>;
  return (
    <div className="space-y-1">
      <p className="text-slate-600">{inward ? '구역 안쪽을' : '구역 바깥쪽을'} 누르거나 끌어 빨간 점선을 맞추세요. 지금 <strong>{cm === '' ? '정하지 않음' : `${cm}cm`}</strong></p>
      <PointPicker assetId={assetId} alt="안전 거리를 그릴 사진" points={polygon} line={line} onDraw={(p) => { const v = marginAt(matrix, polygon, p, inward); if (v !== null) onCm(String(v)); }} />
      {Number(cm) > 0 && !line.length && <p className="font-semibold text-red-700">{inward ? '구역보다 넓어서 물건을 둘 자리가 없습니다. 거리를 줄이세요.' : '사진에 그릴 수 없는 거리입니다.'}</p>}
    </div>
  );
}
