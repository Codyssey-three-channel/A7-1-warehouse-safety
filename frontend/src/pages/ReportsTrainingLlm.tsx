// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/pages/ReportsTrainingLlm.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { FormEvent, PointerEvent, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bot, Download, Printer } from 'lucide-react';
import { apiFetch, formatKST, getToken, kstDate } from '../lib/api';
import { useRuntime } from '../lib/runtime';
import { AlertBadge, AuthImage, StatusBadge } from '../components/Common';

const MAX_PHOTOS = 6;
const MAX_BOXES = 20;
/** 질문 조회 결과가 무엇을 센 것인지. "몇 대"를 물어도 점검 기록이 나올 수 있다. */
// 순위를 물으면(rank_by) 그 답을 맨 앞에 크게 보여 준다
type Top = { name: string; count: number }[];
function Totals({ totals, rankBy }: { totals?: { count: number; zones: Top; objects: Top }; rankBy?: string | null }) {
  if (!totals || totals.count < (rankBy ? 1 : 2)) return null;
  const lines: [string, string, string, Top][] = [['zones', '많이 난 구역', '알림이 가장 많이 난 구역', totals.zones], ['objects', '많이 나온 물건', '알림이 가장 많이 난 물건', totals.objects]];
  lines.sort((a, b) => Number(b[0] === rankBy) - Number(a[0] === rankBy));
  return (
    <>
      {lines.map(([key, label, asked, top]) => {
        if (key !== rankBy) return top.length > 0 && <p key={key} className="text-slate-700">{label}: {top.map((t) => `${t.name} ${t.count}건`).join(', ')}</p>;
        if (!top.length) return <p key={key} className="font-semibold text-amber-800">물건 이름이 적힌 알림이 없어 순위를 셀 수 없습니다.</p>;
        return <p key={key} className="text-sm font-bold text-slate-900">{asked}: {top.map((t) => `${top.findIndex((x) => x.count === t.count) + 1}위 ${t.name} ${t.count}건`).join(', ')}</p>;
      })}
    </>
  );
}

const FOUND: Record<string, (n: number, all?: number, order?: string) => string> = {
  events: (n, all, order) => (all && all > n ? `알림 모두 ${all}건 가운데 ${order === 'urgent' ? '급한 것부터' : '최근'} ${n}건을 보여 줍니다.` : `알림 ${n}건을 보여 줍니다.`),
  inspections: (n) => `점검 기록 ${n}건을 보여 줍니다. 점검할 때마다 한 건씩 쌓이므로 물건의 수가 아닙니다.`,
  zones: (n) => `구역 ${n}곳을 보여 줍니다.`,
};

type Box = [number, number, number, number];
type Boxes = Record<string, Box[]>;

/** 보고서에 넣을 사진 한 장. 버튼을 누르고 얼굴 위를 끌면 그 자리를 더 가린 사진을 서버에서 다시 받는다. */
function ReportPhoto({ id, title, boxes, onBoxes }: { id: string; title: string; boxes: Box[]; onBoxes: (boxes: Box[]) => void }) {
  const [drawing, setDrawing] = useState(false);
  const [drag, setDrag] = useState<Box | null>(null);
  const [size, setSize] = useState({ w: 1280, h: 720 });
  const start = useRef<[number, number] | null>(null);
  const query = boxes.map((b) => `box=${b.join(',')}`).join('&');
  const button = 'rounded border border-slate-300 px-3 py-1.5 font-medium hover:bg-slate-50 disabled:opacity-50';

  function at(e: PointerEvent<SVGSVGElement>): [number, number] {
    const rect = e.currentTarget.getBoundingClientRect();
    const inside = (v: number, max: number) => Math.min(max, Math.max(0, Math.round(v * max)));
    return [inside((e.clientX - rect.left) / rect.width, size.w), inside((e.clientY - rect.top) / rect.height, size.h)];
  }

  function boxTo(e: PointerEvent<SVGSVGElement>): Box | null {
    if (!start.current) return null;
    const [x, y] = at(e);
    const [sx, sy] = start.current;
    return [Math.min(x, sx), Math.min(y, sy), Math.max(x, sx), Math.max(y, sy)];
  }

  function finish(e: PointerEvent<SVGSVGElement>) {
    const box = boxTo(e);
    start.current = null;
    setDrag(null);
    // 살짝 눌린 것은 네모로 보지 않는다
    if (box && boxes.length < MAX_BOXES && box[2] - box[0] >= size.w / 200 && box[3] - box[1] >= size.h / 200) onBoxes([...boxes, box]);
  }

  return (
    <div className="space-y-1">
      <div className="relative overflow-hidden rounded-lg border border-slate-200" onLoadCapture={(e) => { const img = e.target as HTMLImageElement; if (img.naturalWidth) setSize({ w: img.naturalWidth, h: img.naturalHeight }); }}>
        <AuthImage path={`/events/${id}/blurred-photo${query && `?${query}`}`} alt={`얼굴을 가린 알림 사진: ${title}`} className="block w-full" />
        {drawing && (
          <svg data-testid={`face-draw-${id}`} viewBox={`0 0 ${size.w} ${size.h}`} className="absolute inset-0 h-full w-full cursor-crosshair touch-none"
            onPointerDown={(e) => { start.current = at(e); e.currentTarget.setPointerCapture?.(e.pointerId); }}
            onPointerMove={(e) => setDrag(boxTo(e))} onPointerUp={finish} onPointerCancel={() => { start.current = null; setDrag(null); }}>
            {[...boxes, ...(drag ? [drag] : [])].map((b, i) => (
              <rect key={i} x={b[0]} y={b[1]} width={b[2] - b[0]} height={b[3] - b[1]} fill={i < boxes.length ? 'none' : 'rgba(15,23,42,0.6)'} stroke="#f59e0b" strokeWidth={size.w / 300} />
            ))}
          </svg>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" aria-pressed={drawing} disabled={!drawing && boxes.length >= MAX_BOXES} onClick={() => setDrawing(!drawing)} className={button}>{drawing ? '가리기 마침' : '얼굴 직접 가리기'}</button>
        {boxes.length > 0 && <button type="button" onClick={() => onBoxes(boxes.slice(0, -1))} className={button}>마지막 것 취소</button>}
        {boxes.length > 0 && <span className="text-slate-600">직접 가린 곳 {boxes.length}</span>}
      </div>
      {drawing && <p className="text-slate-600">{boxes.length < MAX_BOXES ? '보이는 얼굴 위를 끌어 네모를 그리세요.' : `한 장에 ${MAX_BOXES}곳까지 가릴 수 있습니다.`}</p>}
    </div>
  );
}

/** 보고서에 넣을 알림 사진을 고른다. 얼굴을 가린 사본만 보여 주고, 못 가린 얼굴은 직접 가린다. 사람이 확인해야 상신할 수 있다. */
function PhotoPicker({ picked, onPick, boxes, onBoxes, checked, onCheck }: { picked: string[]; onPick: (ids: string[]) => void; boxes: Boxes; onBoxes: (boxes: Boxes) => void; checked: boolean; onCheck: (v: boolean) => void }) {
  const [events, setEvents] = useState<any[] | null>(null);

  async function open() {
    const [active, closed] = await Promise.all([apiFetch<any[]>('/events?tab=action_required'), apiFetch<any[]>('/events?tab=today_closed')]);
    setEvents([...active, ...closed]);
  }

  return (
    <div className="no-print rounded-xl border border-slate-200 bg-white p-4 shadow-sm text-xs space-y-2">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-bold text-slate-800">공식 보고서에 넣을 사진 ({picked.length}/{MAX_PHOTOS})</h2>
        {!events && <button onClick={open} className="rounded border border-slate-300 px-3 py-1 font-medium hover:bg-slate-50">사진 고르기</button>}
      </div>
      {events?.length === 0 && <div className="text-slate-500">고를 알림이 없습니다.</div>}
      {events && (
        <div className="max-h-40 overflow-y-auto space-y-1">
          {events.map((ev) => (
            <label key={ev.id} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={picked.includes(ev.id)}
                disabled={!picked.includes(ev.id) && picked.length >= MAX_PHOTOS}
                onChange={(e) => { onCheck(false); onPick(e.target.checked ? [...picked, ev.id] : picked.filter((id) => id !== ev.id)); onBoxes(Object.fromEntries(Object.entries(boxes).filter(([id]) => id !== ev.id))); }}
              />
              {ev.title} <span className="text-slate-500">{formatKST(ev.opened_at)}</span>
            </label>
          ))}
        </div>
      )}
      {picked.length > 0 && (
        <>
          <div className="grid gap-3 sm:grid-cols-2">
            {picked.map((id) => (
              <ReportPhoto key={id} id={id} title={events?.find((ev) => ev.id === id)?.title ?? id} boxes={boxes[id] ?? []}
                onBoxes={(b) => { onCheck(false); onBoxes({ ...boxes, [id]: b }); }} />
            ))}
          </div>
          <label className="flex items-center gap-2 font-semibold">
            <input type="checkbox" checked={checked} onChange={(e) => onCheck(e.target.checked)} />
            모든 사진에서 얼굴이 보이지 않는 것을 확인했습니다. 보이면 직접 가리거나 그 사진을 빼 주세요.
          </label>
        </>
      )}
    </div>
  );
}

export function ReportsPage() {
  const [photos, setPhotos] = useState<string[]>([]);
  const [faceBoxes, setFaceBoxes] = useState<Boxes>({});
  const [facesChecked, setFacesChecked] = useState(false);
  const [gran, setGran] = useState<'daily' | 'weekly' | 'monthly' | 'yearly'>('weekly');
  const [day, setDay] = useState(() => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Seoul' }));
  const year = Number(day.slice(0, 4));
  const period = `granularity=${gran}&year=${year}${gran === 'daily' ? `&date=${day}` : ''}`;
  const [dataType, setDataType] = useState<'INTERNAL_5S' | 'LEGAL_REF'>('INTERNAL_5S');
  const [zones, setZones] = useState<any[]>([]);
  const [zoneId, setZoneId] = useState('');
  const query = `${period}&data_type=${dataType}${zoneId ? `&zone_id=${zoneId}` : ''}`;
  const [data, setData] = useState<any | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    setData(await apiFetch(`/reports/summary?${query}`));
  }

  useEffect(() => {
    load();
  }, [query]);

  useEffect(() => {
    apiFetch<any[]>('/zones').then(setZones);
  }, []);

  async function downloadCsv() {
    const token = getToken();
    const resp = await fetch(`/api/v1/reports/export.csv?${query}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `safety_report_${dataType}_${gran}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function downloadPdf(reportId: string, revisionNo: number) {
    const token = getToken();
    const resp = await fetch(`/api/v1/reports/${reportId}/pdf`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) {
      setMsg(`PDF 다운로드 실패 (HTTP ${resp.status})`);
      return;
    }
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `official_report_${reportId.slice(0, 8)}_v${revisionNo}.pdf`;
    a.click();
    URL.revokeObjectURL(url);
  }

  async function submitOfficial() {
    try {
      const r = await apiFetch('/reports/submit-official', {
        method: 'POST',
        body: JSON.stringify({ granularity: gran.toUpperCase(), year, date: gran === 'daily' ? day : undefined, data_type: dataType, zone_id: zoneId || undefined, photo_event_ids: photos, faces_checked: facesChecked, photo_boxes: faceBoxes }),
      });
      setPhotos([]);
      setFaceBoxes({});
      setFacesChecked(false);
      setMsg(`공식 보고서 결재 상신 완료 (${r.approval_request_id.slice(0, 8)}…) — 승인 시 SHA-256 불변 잠금`);
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-slate-900">보고서 (SCR-08 · F-10)</h1>
          <p className="text-xs text-slate-500">정상률 = 정상 / (총점검 - 점검불가 - 걸침 - 사용·수리 중) · 연간 = 달력연도(1~12월, Q31)</p>
        </div>
        <div className="no-print flex flex-wrap gap-2 text-xs">
          <select className="rounded border border-slate-300 bg-white px-2.5 py-1.5" value={gran} onChange={(e) => setGran(e.target.value as any)}>
            <option value="daily">일간</option>
            <option value="weekly">주간</option>
            <option value="monthly">월간</option>
            <option value="yearly">연간 (달력연도 1~12월)</option>
          </select>
          {gran === 'daily' && <input type="date" aria-label="날짜" className="rounded border border-slate-300 bg-white px-2.5 py-1.5" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />}
          <select className="rounded border border-slate-300 bg-white px-2.5 py-1.5" value={dataType} onChange={(e) => setDataType(e.target.value as any)}>
            <option value="INTERNAL_5S">내부 3정5S</option>
            <option value="LEGAL_REF">법정 참고 (초안)</option>
          </select>
          <select aria-label="구역" className="rounded border border-slate-300 bg-white px-2.5 py-1.5" value={zoneId} onChange={(e) => setZoneId(e.target.value)}>
            <option value="">모든 구역</option>
            {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
          </select>
          <button onClick={downloadCsv} className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-3 py-1.5 font-medium hover:bg-slate-50"><Download className="h-3.5 w-3.5" /> CSV</button>
          <button onClick={() => window.print()} className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-3 py-1.5 font-medium hover:bg-slate-50"><Printer className="h-3.5 w-3.5" /> PDF 인쇄</button>
          <button onClick={submitOfficial} disabled={photos.length > 0 && !facesChecked} className="disabled:opacity-50 rounded bg-sky-600 px-3 py-1.5 font-semibold text-white hover:bg-sky-700">공식 보고서 결재 상신</button>
        </div>
      </div>

      {dataType === 'LEGAL_REF' && (
        <div className="rounded-lg border border-amber-300 bg-amber-50 px-4 py-2 text-xs text-amber-900 font-medium">
          ※ 법정 참고 초안입니다. 안전 담당자의 최신 법령 검증이 필수이며, 법정 안전 점검을 대체하지 않습니다.
        </div>
      )}
      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <PhotoPicker picked={photos} onPick={setPhotos} boxes={faceBoxes} onBoxes={setFaceBoxes} checked={facesChecked} onCheck={setFacesChecked} />

      {data && (
        <>
          <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
            {[
              { k: '총 점검', v: data.total_inspections },
              { k: '정상률 (%)', v: data.normal_rate_pct !== null ? `${data.normal_rate_pct}%` : 'N/A' },
              { k: '걸침 (위반 제외)', v: data.boundary_count },
              { k: '점검 불가 (정상 제외)', v: data.unavailable_count },
              { k: '사용·수리 중 (정상률 제외)', v: data.planned_count },
              { k: '확정 위반 / 잠정', v: `${data.confirmed_violations} / ${data.provisional_alerts}` },
              { k: '총 이벤트', v: data.total_events },
              { k: '종결 건수', v: data.closed_events },
              { k: '조치 뒤 재발', v: data.recurred_events ?? 0 },
              { k: '조치 완료율', v: data.closure_rate_pct !== null ? `${data.closure_rate_pct}%` : 'N/A' },
              { k: '평균 확인 시간', v: data.avg_ack_minutes !== null ? `${data.avg_ack_minutes}분` : 'N/A' },
              { k: '평균 처리 시간', v: data.avg_resolve_minutes !== null ? `${data.avg_resolve_minutes}분` : 'N/A' },
            ].map((item) => (
              <div key={item.k} className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
                <div className="text-[11px] text-slate-500">{item.k}</div>
                <div className="text-xl font-bold text-slate-900 mt-0.5">{item.v}</div>
              </div>
            ))}
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-slate-800 mb-2">기간이 끝날 때 처리되지 않은 알림 {data.open_events}건</h2>
            <div className="space-y-1 text-xs">
              {(data.open_cases || []).map((c: any) => (
                <div key={c.id} className="flex flex-wrap items-center gap-2">
                  <AlertBadge level={c.alert_level} />
                  <Link to={`/alerts/${c.id}`} className="font-medium text-slate-800 hover:underline">{c.title}</Link>
                  <StatusBadge status={c.action_status} />
                  <span className="text-slate-500">{formatKST(c.opened_at)}</span>
                  {c.remind_count > 0 && <span className="text-orange-700">재알림 {c.remind_count}회</span>}
                </div>
              ))}
              {data.open_events > (data.open_cases || []).length && <div className="text-slate-500">오래된 {data.open_cases.length}건만 표시합니다.</div>}
            </div>
          </div>

          {(data.recurred_zones || []).length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-800 mb-2">조치해도 다시 생기는 구역</h2>
              <div className="flex flex-wrap gap-2 text-xs">
                {data.recurred_zones.map((z: any) => <span key={z.zone_id} className="rounded bg-violet-50 border border-violet-200 px-2 py-0.5 text-violet-800">{z.zone_name} {z.count}건</span>)}
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-slate-800 mb-3">일자별 발생 추이 (captured_at KST · {data.period_start} ~ {data.period_end})</h2>
            <div className="flex items-end gap-3 h-36">
              {(data.daily_trend || []).length === 0 ? (
                <div className="text-xs text-slate-400 m-auto">집계 기간 내 이벤트 없음</div>
              ) : (
                data.daily_trend.map((pt: any) => (
                  <div key={pt.date} className="flex flex-col items-center gap-1 flex-1 max-w-20">
                    <span className="text-[11px] font-bold text-sky-700">{pt.count}</span>
                    <div className="w-full rounded-t bg-sky-500" style={{ height: `${Math.max(12, pt.count * 22)}px` }} />
                    <span className="text-[10px] text-slate-500">{pt.date.slice(5)}</span>
                  </div>
                ))
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-slate-800 mb-2">저장된 보고서 · 공식 확정 스냅샷</h2>
            <div className="space-y-2 text-xs">
              {(data.saved_reports || []).map((r: any) => (
                <div key={r.id} className="flex flex-wrap items-center justify-between border border-slate-200 rounded-lg px-3 py-2">
                  <div>
                    <span className="font-bold">{r.title}</span> <span className="text-slate-400">v{r.revision_no} · {r.data_type}</span>
                    {r.snapshot_sha256 && (
                      <div className="text-[10px] font-mono text-emerald-700">SHA-256: {r.snapshot_sha256}</div>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    {r.pdf_expired && <span className="text-slate-500">PDF 보관 기간(3년) 지남</span>}
                    {r.pdf_asset_id && (
                      <button
                        type="button"
                        onClick={() => downloadPdf(r.id, r.revision_no)}
                        className="inline-flex items-center gap-1 rounded border border-emerald-300 bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-800 hover:bg-emerald-100"
                      >
                        <Download className="h-3 w-3" /> PDF
                      </button>
                    )}
                    <StatusBadge status={r.status} />
                  </div>
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export function TrainingPage() {
  const [rows, setRows] = useState<any[]>([]);
  const [group, setGroup] = useState('');
  const [summary, setSummary] = useState('');
  const [attendees, setAttendees] = useState('');
  const [day, setDay] = useState(kstDate());
  const [eventId, setEventId] = useState('');
  const [events, setEvents] = useState<any[]>([]);
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    setRows(await apiFetch<any[]>('/training-records'));
  }

  useEffect(() => {
    load();
    apiFetch<any[]>('/events?tab=all').then((list) => setEvents(list.slice(0, 100))).catch(() => {});
  }, []);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    try {
      await apiFetch('/training-records', {
        method: 'POST',
        body: JSON.stringify({
          target_group: group,
          summary,
          trained_on: day,
          related_event_id: eventId || null,
          attendees_json: attendees.split(',').map((s) => s.trim()).filter(Boolean),
        }),
      });
      setMsg('교육 이력 즉시 반영 완료 (NOTIFY_ONLY 사후 통보)');
      setGroup('');
      setSummary('');
      setEventId('');
      load();
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">교육 · 개선 관리 (SCR-09 · F-11, P1)</h1>
      {msg && <div className="rounded-lg bg-emerald-50 border border-emerald-200 px-3 py-2 text-xs text-emerald-800">{msg}</div>}
      <div className="grid lg:grid-cols-3 gap-4">
        <form onSubmit={onSubmit} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2.5 text-xs">
          <h2 className="text-sm font-bold text-slate-800">교육 이력 등록 (사후 통보)</h2>
          <label className="block">대상 그룹<input required className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={group} onChange={(e) => setGroup(e.target.value)} placeholder="예: 라인 A 야간조" /></label>
          <label className="block">교육 내용<textarea required rows={3} className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={summary} onChange={(e) => setSummary(e.target.value)} /></label>
          <label className="block">교육한 날<input required type="date" max={kstDate()} className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={day} onChange={(e) => setDay(e.target.value)} /></label>
          <label className="block">관련 알림 (최근 100건)
            <select className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={eventId} onChange={(e) => setEventId(e.target.value)}>
              <option value="">없음</option>
              {events.map((ev) => <option key={ev.id} value={ev.id}>{kstDate(ev.opened_at)} · {ev.title}</option>)}
            </select>
          </label>
          <label className="block">참석자 (쉼표 구분)<input className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={attendees} onChange={(e) => setAttendees(e.target.value)} /></label>
          <button className="w-full rounded-lg bg-sky-600 py-2 font-semibold text-white">등록 (즉시 반영)</button>
        </form>
        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2">
          <h2 className="text-sm font-bold text-slate-800">등록된 교육 이력</h2>
          {rows.map((r) => (
            <div key={r.id} className="rounded-lg border border-slate-200 p-3 text-xs">
              <div className="flex justify-between font-bold">
                <span>{r.target_group}</span>
                <span className="text-slate-500 font-normal">{kstDate(r.trained_at)}</span>
              </div>
              <p className="text-slate-700 mt-1">{r.summary}</p>
              {r.related_event_id && <Link to={`/alerts/${r.related_event_id}`} className="text-sky-700 hover:underline">관련 알림: {r.related_event_title}</Link>}
              {r.attendees_json?.length > 0 && <div className="text-[11px] text-slate-500 mt-1">참석: {r.attendees_json.join(', ')}</div>}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function TermForm({ term, saveLabel, onSaved }: { term?: string; saveLabel: string; onSaved: () => void }) {
  const [word, setWord] = useState(term ?? '');
  const [meaning, setMeaning] = useState('');
  const [error, setError] = useState<string | null>(null);

  async function save(e: FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await apiFetch('/llm/glossary', { method: 'POST', body: JSON.stringify({ term: word, meaning }) });
      setMeaning('');
      if (!term) setWord('');
      onSaved();
    } catch (err: any) {
      setError(`저장하지 못했습니다: ${err.message}`);
    }
  }

  return (
    <form onSubmit={save} className="flex flex-wrap items-center gap-2 text-xs">
      {term ? <b className="text-slate-900">{term}</b> : <input required maxLength={60} aria-label="용어" placeholder="용어" className="w-32 rounded border border-slate-300 px-2 py-1.5" value={word} onChange={(e) => setWord(e.target.value)} />}
      <input required maxLength={300} aria-label={term ? `${term}의 뜻` : '뜻'} placeholder="뜻 (예: A동 비상구 구역을 줄여 부르는 말)" className="min-w-48 flex-1 rounded border border-slate-300 px-2 py-1.5" value={meaning} onChange={(e) => setMeaning(e.target.value)} />
      <button className="rounded bg-sky-600 px-3 py-1.5 font-semibold text-white">{saveLabel}</button>
      {error && <span className="text-red-700">{error}</span>}
    </form>
  );
}

function GlossaryPanel({ version }: { version: number }) {
  const [data, setData] = useState<{ terms: any[]; gaps: any[]; builtin?: string[][] }>({ terms: [], gaps: [] });
  const [error, setError] = useState<string | null>(null);

  function load() {
    apiFetch('/llm/glossary').then((d) => { setData(d); setError(null); }).catch((err: any) => setError(err.message));
  }
  useEffect(load, [version]);

  async function call(path: string, method: string) {
    try {
      await apiFetch(path, { method });
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 text-xs">
      <h2 className="text-sm font-bold text-slate-900">용어 사전</h2>
      {error && <p className="text-red-700">오류: {error}</p>}
      {data.gaps.length > 0 && (
        <div className="space-y-2 rounded-lg bg-amber-50 p-3">
          <h3 className="font-bold text-amber-900">사전에 없는 말 {data.gaps.length}개</h3>
          {data.gaps.map((g) => (
            <div key={g.id} className="space-y-1">
              <p className="text-slate-600">“{g.question}” ({g.asked_count}번 나옴)</p>
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex-1"><TermForm term={g.term} saveLabel="사전에 추가" onSaved={load} /></div>
                <button onClick={() => call(`/llm/glossary/gaps/${g.id}/dismiss`, 'POST')} className="text-slate-600 underline">사전에 넣을 말이 아님</button>
              </div>
            </div>
          ))}
        </div>
      )}
      <TermForm saveLabel="추가" onSaved={load} />
      {data.builtin && (
        <details className="text-slate-600">
          <summary className="cursor-pointer">미리 넣어 둔 물건 이름 (등록하지 않아도 알아듣습니다)</summary>
          {data.builtin.map((names) => <div key={names[0]} className="pt-1">{names[0]} = {names.slice(1).join(', ')}</div>)}
        </details>
      )}
      {data.terms.length === 0 ? (
        <p className="text-slate-500">아직 추가한 말이 없습니다.</p>
      ) : (
        <ul className="divide-y divide-slate-100">
          {data.terms.map((t) => (
            <li key={t.id} className="flex items-center gap-3 py-1.5">
              <b className="text-slate-900">{t.term}</b>
              <span className="flex-1 text-slate-700">{t.meaning}</span>
              <button onClick={() => call(`/llm/glossary/${t.id}`, 'DELETE')} aria-label={`${t.term} 삭제`} className="text-slate-500 underline">삭제</button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export function AssistantPage() {
  const { llm_backend } = useRuntime();
  const local = llm_backend === 'mock' || llm_backend === 'ollama';
  const [tab, setTab] = useState<'query' | 'draft'>('query');
  const [prompt, setPrompt] = useState('우선 확인 미완료 알림 보여줘');
  const [queryRes, setQueryRes] = useState<any | null>(null);
  const [draftRes, setDraftRes] = useState<any | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [glossaryVersion, setGlossaryVersion] = useState(0);

  async function runQuery(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    await ask();
  }

  async function ask(skip_unknown = false) {
    try {
      setQueryRes(await apiFetch('/llm/query', { method: 'POST', body: JSON.stringify({ prompt, skip_unknown }) }));
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
    setGlossaryVersion((v) => v + 1);
  }

  async function runDraft(e: FormEvent) {
    e.preventDefault();
    setMsg(null);
    try {
      setDraftRes(await apiFetch('/llm/config-drafts', { method: 'POST', body: JSON.stringify({ prompt }) }));
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
  }

  async function submitDraft() {
    if (!draftRes) return;
    try {
      const r = await apiFetch(`/llm/config-drafts/${draftRes.draft_id}/submit-approval`, { method: 'POST' });
      setMsg(`LLM 설정 초안 F-15 결재 상신 완료 (${r.approval_request_id.slice(0, 8)}…) — 승인 전 DB 반영 0건`);
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
  }

  const unknown: string[] = queryRes?.unknown_terms ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Bot className="h-6 w-6 text-sky-600" />
          <div>
            <h1 className="text-xl font-bold text-slate-900">질문 조회 (SCR-10 · F-12)</h1>
            <span className="inline-block rounded-full bg-emerald-100 text-emerald-800 px-2 py-0.5 text-[10px] font-bold">
              {local ? '외부 전송 0건 · 로컬 allowlist 읽기 전용' : '질문 문장이 외부 API로 나갈 수 있습니다. 이름을 쓰지 마세요. 조회 결과와 사진은 보내지 않습니다'}
            </span>
          </div>
        </div>
        <div className="flex gap-1 bg-white border border-slate-200 rounded-lg p-1 text-xs">
          <button onClick={() => { setTab('query'); setPrompt('우선 확인 미완료 알림 보여줘'); }} className={`px-3 py-1 rounded font-semibold ${tab === 'query' ? 'bg-sky-600 text-white' : 'text-slate-600'}`}>F-12a 자연어 조회</button>
          <button onClick={() => { setTab('draft'); setPrompt('비상구 안전 마진을 65cm로, 쿨다운을 5분으로 조정하는 초안 만들어줘'); }} className={`px-3 py-1 rounded font-semibold ${tab === 'draft' ? 'bg-sky-600 text-white' : 'text-slate-600'}`}>F-12b 설정 초안</button>
        </div>
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <form onSubmit={tab === 'query' ? runQuery : runDraft} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm flex gap-2">
        <input className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm" value={prompt} onChange={(e) => setPrompt(e.target.value)} />
        <button className="rounded-lg bg-sky-600 px-5 py-2 text-sm font-semibold text-white">실행</button>
      </form>

      {tab === 'query' && queryRes && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 text-xs">
          <div className="flex flex-wrap gap-2 items-center">
            <span className={`rounded px-2 py-0.5 font-bold ${queryRes.valid ? 'bg-emerald-100 text-emerald-800' : unknown.length || queryRes.unclear || queryRes.read_only ? 'bg-amber-100 text-amber-800' : 'bg-red-100 text-red-800'}`}>
              {queryRes.valid ? 'allowlist 검증 통과' : unknown.length ? '뜻을 모르는 말이 있음' : queryRes.read_only ? '조회만 할 수 있음' : queryRes.unclear ? '질문을 알아듣지 못함' : '보안 정책 차단'}
            </span>
            <span className="text-slate-500">모델: {queryRes.model_used} · egress: {queryRes.egress_bytes} bytes</span>
          </div>
          {queryRes.error && <div className={`font-medium ${unknown.length || queryRes.unclear || queryRes.read_only ? 'text-amber-800' : 'text-red-700'}`}>{queryRes.error}</div>}
          {!queryRes.valid && unknown.map((term) => <TermForm key={term} term={term} saveLabel="사전에 추가하고 다시 조회" onSaved={() => ask()} />)}
          {!queryRes.valid && unknown.length > 0 && (
            <button onClick={() => ask(true)} className="rounded-lg border border-slate-300 px-3 py-1.5 font-semibold text-slate-700">이 말을 빼고 조회</button>
          )}
          {queryRes.valid && unknown.length > 0 && <p className="text-amber-800">뜻을 몰라 빼고 조회한 말: {unknown.join(', ')}</p>}
          {queryRes.used_terms?.length > 0 && <p className="text-slate-500">사전에서 찾은 말: {queryRes.used_terms.join(', ')}</p>}
          {queryRes.applied_plan?.summary_ko && <p className="text-slate-700">LLM이 이해한 질문: {queryRes.applied_plan.summary_ko}</p>}
          {queryRes.applied_plan?.rank_by && <Totals totals={queryRes.totals} rankBy={queryRes.applied_plan.rank_by} />}
          {queryRes.applied_plan && (
            <pre className="rounded bg-slate-900 text-slate-100 p-3 text-[11px] overflow-x-auto">{JSON.stringify(queryRes.applied_plan, null, 2)}</pre>
          )}
          {queryRes.rows?.length > 0 && FOUND[queryRes.applied_plan?.table] && <p className="font-semibold text-slate-800">{FOUND[queryRes.applied_plan.table](queryRes.rows.length, queryRes.totals?.count, queryRes.applied_plan.order)}</p>}
          {queryRes.valid && queryRes.rows?.length === 0 && <p className="font-semibold text-slate-800">{queryRes.open_outside_period > 0 ? '이 기간에 생긴 알림은 없습니다.' : '찾은 것이 없습니다.'} 카메라가 보지 못한 곳의 일은 알 수 없습니다.</p>}
          {queryRes.open_outside_period > 0 && <p className="font-semibold text-amber-800">이 기간 밖에 처리가 끝나지 않은 알림이 {queryRes.open_outside_period}건 있습니다.</p>}
          {!queryRes.applied_plan?.rank_by && <Totals totals={queryRes.totals} />}
          {queryRes.rows?.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-t border-slate-200">
                <thead><tr className="bg-slate-50">{Object.keys(queryRes.rows[0]).map((k) => <th key={k} className="px-2 py-1.5">{k}</th>)}</tr></thead>
                <tbody className="divide-y divide-slate-100">
                  {queryRes.rows.map((r: any, idx: number) => (
                    <tr key={idx}>{Object.values(r).map((v: any, i: number) => <td key={i} className="px-2 py-1.5">{String(v ?? '-')}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {tab === 'query' && <GlossaryPanel version={glossaryVersion} />}

      {tab === 'draft' && draftRes && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3 text-xs">
          <div className="font-bold text-slate-800">생성된 설정 초안 (직접 저장 버튼 없음 — 결재라인 필수)</div>
          <pre className="rounded bg-slate-900 text-amber-200 p-3 text-[11px] overflow-x-auto">{JSON.stringify(draftRes.proposed_json, null, 2)}</pre>
          <button onClick={submitDraft} className="rounded-lg bg-sky-600 px-4 py-2 font-semibold text-white">F-15 결재라인으로 상신 (4-eyes)</button>
        </div>
      )}
    </div>
  );
}
