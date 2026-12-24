// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { FormEvent, useEffect, useRef, useState } from 'react';
import { apiFetch } from '../lib/api';
import { OBJECT_CLASSES } from '../lib/labels';

const MAX_PHOTOS = 20;
const SPLITS = { train: '학습용', val: '학습 중 확인용', test: '평가용' };

/** 학습 사진 여러 장 올리기 (F-13). 합성 사진은 평가용에 넣지 못한다. */
export default function DatasetUpload() {
  const [sets, setSets] = useState<any[]>([]);
  const [setId, setSetId] = useState('');
  const [name, setName] = useState('');
  const [label, setLabel] = useState('cardboard_box');
  const [split, setSplit] = useState<keyof typeof SPLITS>('train');
  const [synthetic, setSynthetic] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ saved: number; skipped: { name: string; reason: string }[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const cls = 'mt-0.5 w-full rounded border border-slate-300 px-2.5 py-1.5';

  const load = () => apiFetch<any[]>('/custom-datasets').then(setSets).catch(() => {});
  useEffect(() => { load(); }, []);

  async function upload(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    setResult(null);
    if (files.length > MAX_PHOTOS) return setErr(`한 번에 ${MAX_PHOTOS}장까지 올릴 수 있습니다.`);
    setBusy(true);
    try {
      let id = setId;
      if (!id) {
        id = (await apiFetch('/custom-datasets', { method: 'POST', body: JSON.stringify({ name: name.trim() }) })).id;
        setSetId(id); // 올리기가 실패해 다시 눌러도 같은 묶음을 또 만들지 않는다
      }
      const form = new FormData();
      form.append('split', split);
      form.append('label', label);
      form.append('is_synthetic', String(synthetic));
      files.forEach((f) => form.append('files', f));
      setResult(await apiFetch(`/custom-datasets/${id}/photos`, { method: 'POST', body: form }));
      setFiles([]);
      if (input.current) input.current.value = '';
    } catch (e2: any) {
      setErr(e2.message);
    } finally {
      setBusy(false);
      load();
    }
  }

  return (
    <form onSubmit={upload} className="space-y-3 text-xs">
      <h2 className="text-sm font-bold text-slate-800">학습 사진 올리기</h2>
      <p className="text-slate-600">기한 없이 보관하므로 <strong>사람이 없는 사진</strong>만 올립니다. 사람이 보이면 저장하지 않습니다.</p>
      <label className="block">사진 묶음
        <select className={cls} value={setId} onChange={(e) => setSetId(e.target.value)}>
          <option value="">새 묶음 만들기</option>
          {sets.map((s) => <option key={s.id} value={s.id}>{s.name} (학습 {s.counts.train} · 확인 {s.counts.val} · 평가 {s.counts.test})</option>)}
        </select>
      </label>
      {!setId && <label className="block">새 묶음 이름<input required pattern=".*\S.*" maxLength={120} className={cls} value={name} onChange={(e) => setName(e.target.value)} placeholder="예: 소화기 보강" /></label>}
      <label className="block">물건 종류
        <select className={cls} value={label} onChange={(e) => setLabel(e.target.value)}>
          {OBJECT_CLASSES.filter(([k]) => k !== 'person').map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </label>
      <label className="flex items-center gap-2">
        <input type="checkbox" checked={synthetic} onChange={(e) => { setSynthetic(e.target.checked); if (e.target.checked && split === 'test') setSplit('train'); }} />
        직접 찍지 않고 만들어 낸 사진 (합성)
      </label>
      <label className="block">쓰는 곳
        <select className={cls} value={split} onChange={(e) => setSplit(e.target.value as keyof typeof SPLITS)}>
          {Object.entries(SPLITS).map(([k, v]) => <option key={k} value={k} disabled={k === 'test' && synthetic}>{v}{k === 'test' && synthetic ? ' (합성 사진은 안 됨)' : ''}</option>)}
        </select>
      </label>
      <label className="block">사진 (JPG, PNG, WEBP · 한 번에 {MAX_PHOTOS}장)
        <input ref={input} required multiple type="file" accept="image/jpeg,image/png,image/webp" className="mt-0.5 block w-full" onChange={(e) => setFiles([...(e.target.files || [])])} />
      </label>
      <button disabled={busy} className="w-full rounded-lg bg-sky-600 py-2 font-semibold text-white disabled:opacity-50">{busy ? '올리는 중입니다' : '사진 올리기'}</button>
      {err && <p role="alert" className="text-red-700">{err}</p>}
      {result && (
        <div role="status" className="rounded border border-slate-200 bg-slate-50 p-2">
          {result.saved}장을 저장했습니다.
          {result.skipped.length > 0 && <ul className="mt-1 text-red-700">{result.skipped.map((s, i) => <li key={i}>{s.name}: {s.reason}</li>)}</ul>}
        </div>
      )}
    </form>
  );
}
