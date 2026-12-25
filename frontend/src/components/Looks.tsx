// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { ReactNode } from 'react';
import { AuthImage } from './Common';

/** 등록한 모습(물건의 윤곽 안쪽 사진)을 나란히 보여 준다. */
export default function Looks({ ids, label, action }: { ids: string[]; label: (id: string, index: number) => string; action?: (id: string) => ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2">
      {ids.map((id, i) => (
        <figure key={id} className="rounded border border-slate-200 bg-slate-100 p-1">
          <AuthImage assetId={id} alt={label(id, i)} className="mx-auto max-h-28 object-contain" />
          <figcaption className="text-center text-slate-600">{label(id, i)}{action?.(id)}</figcaption>
        </figure>
      ))}
    </div>
  );
}
