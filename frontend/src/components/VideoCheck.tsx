// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { FormEvent, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../lib/api';
import { VERDICTS } from '../lib/labels';
import { AuthImage } from './Common';

const clock = (sec: number) => `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, '0')}`;
const input = 'mt-0.5 w-full rounded border border-slate-300 px-2 py-1';

/** 영상 파일을 올려 일정한 간격의 사진으로 점검한다 (F-17). */
export default function VideoCheck({ cameraId, onDone }: { cameraId: string; onDone: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [interval, setIntervalSec] = useState('');
  const [startedAt, setStartedAt] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState<any | null>(null);
  const [shown, setShown] = useState(0);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!file) return;
    const fd = new FormData();
    fd.append('camera_id', cameraId);
    if (interval) fd.append('interval_sec', interval);
    if (startedAt) fd.append('recorded_at', new Date(startedAt).toISOString());
    fd.append('file', file);
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const r = await apiFetch<any>('/inspections/video', { method: 'POST', body: fd });
      setResult(r);
      setShown(Math.max(0, r.frames.findIndex((f: any) => f.verdict !== 'NORMAL')));
      onDone();
    } catch (err: any) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const frame = result?.frames[shown];
  const recordOnly = result?.frames.filter((f: any) => f.record_only).length;
  return (
    <form onSubmit={send} className="space-y-2 border-t border-slate-100 pt-2">
      <label className="block">영상 (최대 200MB, 10분)<input type="file" accept="video/*" required onChange={(e) => setFile(e.target.files?.[0] || null)} className="mt-0.5 block w-full text-xs" /></label>
      <label className="block">사진을 뽑는 간격(초). 비우면 이 카메라의 점검 주기<input type="number" min={1} max={3600} className={input} value={interval} onChange={(e) => setIntervalSec(e.target.value)} /></label>
      <label className="block">찍기 시작한 시각. 비우면 방금 끝난 영상으로 봅니다<input type="datetime-local" className={input} value={startedAt} onChange={(e) => setStartedAt(e.target.value)} /></label>
      <button disabled={!file || busy} className="w-full rounded bg-sky-600 py-1.5 font-semibold text-white disabled:opacity-50">{busy ? '점검하는 중입니다. 몇 분 걸릴 수 있습니다' : '영상 점검'}</button>
      {error && <p role="alert" className="text-red-700">오류: {error}</p>}
      {result && (
        <div className="space-y-1.5" data-testid="video-result">
          <p className="font-semibold">{result.interval_sec}초마다 {result.frames.length}장을 점검했습니다. 알림 {result.event_ids.length}건</p>
          {result.other_view && <p className="font-semibold text-red-700">영상이 이 카메라의 기준 사진과 다른 곳을 찍었습니다. 구역이 맞지 않아 판정을 믿을 수 없습니다.</p>}
          {recordOnly > 0 && <p className="text-amber-800">{recordOnly}장은 이미 점검한 사진보다 앞선 시각이라 기록만 하고 알리지 않았습니다.</p>}
          <div className="flex flex-wrap gap-1">
            {result.frames.map((f: any, i: number) => (
              <button type="button" key={f.inspection_id} onClick={() => setShown(i)} aria-pressed={i === shown}
                className={`rounded border px-1.5 py-0.5 ${i === shown ? 'ring-2 ring-sky-500' : ''} ${f.verdict === 'NORMAL' ? 'border-emerald-300 bg-emerald-50 text-emerald-800' : 'border-red-300 bg-red-50 text-red-800'}`}>
                {clock(f.sec)} {VERDICTS[f.verdict] || f.verdict}
              </button>
            ))}
          </div>
          <AuthImage assetId={frame.overlay_asset_id} alt={`${clock(frame.sec)} 판정 사진`} />
          {result.event_ids.map((id: string, i: number) => <Link key={id} to={`/alerts/${id}`} className="block font-semibold text-sky-700 underline">알림 {i + 1} 보기</Link>)}
        </div>
      )}
    </form>
  );
}
