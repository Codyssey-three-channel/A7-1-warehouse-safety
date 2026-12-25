// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/pages/AlertPages.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { apiFetch, formatKST, query } from '../lib/api';
import { AlertBadge, AuthImage, DemoControlBar, Handled, StatusBadge } from '../components/Common';
import { useLiveReload } from '../lib/live';

const VERDICT_LABELS: Record<string, string> = {
  FULL_ABSENCE: '0개',
  LOW_QUANTITY: '일부 부족',
  OVER_QUANTITY: '최대 수량 초과',
  WRONG_ITEM: '다른 물건',
  NEEDS_REVIEW: '판독 애매',
  UNVERIFIABLE: '볼 수 없음',
  INSPECTION_UNAVAILABLE: '카메라 끊김',
};

export function AlertListPage() {
  const [tab, setTab] = useState<'action_required' | 'today_closed'>('action_required');
  const [levelFilter, setLevelFilter] = useState('');
  const [filters, setFilters] = useState({ zone_id: '', assignee_id: '', date_from: '', date_to: '' });
  const [zones, setZones] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [rows, setRows] = useState<any[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [hours, setHours] = useState(2);
  const [msg, setMsg] = useState<string | null>(null);
  const lastLoad = useRef(0);
  const setFilter = (key: string) => (e: { target: { value: string } }) => setFilters({ ...filters, [key]: e.target.value });
  const box = 'rounded border border-slate-300 bg-white px-2 py-1';
  const canPick = (ev: any) => tab === 'action_required' && ev.can_handle !== false && ev.alert_level !== 'PRIORITY' && !ev.is_priority_zone && ['ALERT_OPEN', 'ACKNOWLEDGED', 'IN_PROGRESS'].includes(ev.action_status);

  async function markInUse() {
    try {
      const r = await apiFetch('/events/bulk-in-use', { method: 'POST', body: JSON.stringify({ event_ids: picked, valid_hours: hours }) });
      setMsg(r.message);
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  async function load() {
    setPicked([]);
    const id = ++lastLoad.current;
    const list = await apiFetch<any[]>(`/events?${query({ tab, alert_level: levelFilter, ...filters })}`);
    if (id === lastLoad.current) setRows(list); // 조건을 빨리 바꾸면 먼저 보낸 요청이 늦게 올 수 있다
  }

  useEffect(() => {
    setMsg(null);
    load().catch((e) => setMsg(`오류: ${e.message}`));
  }, [tab, levelFilter, filters]);
  useEffect(() => {
    apiFetch<any[]>('/zones').then(setZones).catch(() => {});
    apiFetch<any[]>('/users').then(setUsers).catch(() => {});
  }, []);
  // 고르는 중에는 다시 읽지 않는다. 선택이 풀린다
  useLiveReload(() => load().catch(() => {}), (u) => picked.length === 0 && (u.type.startsWith('event.') || u.type === 'approval.updated'));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-slate-900">안전 알림 목록 (SCR-06)</h1>
          <p className="text-xs text-slate-500">당일 종결(resolved_at KST)과 조치 필요 목록을 명확히 분리합니다 (Q10 · Q31).</p>
        </div>
        <div className="flex gap-1 bg-white border border-slate-200 rounded-lg p-1 text-xs">
          <button onClick={() => setTab('action_required')} className={`px-3 py-1.5 rounded-md font-semibold ${tab === 'action_required' ? 'bg-red-600 text-white' : 'text-slate-600'}`}>
            조치 필요
          </button>
          <button onClick={() => setTab('today_closed')} className={`px-3 py-1.5 rounded-md font-semibold ${tab === 'today_closed' ? 'bg-emerald-600 text-white' : 'text-slate-600'}`}>
            당일 종결
          </button>
        </div>
      </div>

      <DemoControlBar onRan={load} />

      <div className="flex flex-wrap items-center gap-2 text-xs">
        {[['', '전체'], ['PRIORITY', '우선 확인'], ['NEEDS_REVIEW', '확인 필요'], ['CAUTION', '주의']].map(([val, lbl]) => (
          <button
            key={val}
            onClick={() => setLevelFilter(val)}
            className={`rounded-full px-3 py-1 border font-medium ${levelFilter === val ? 'bg-slate-800 text-white border-slate-800' : 'bg-white text-slate-700 border-slate-300'}`}
          >
            {lbl}
          </button>
        ))}
        <select aria-label="구역" className={box} value={filters.zone_id} onChange={setFilter('zone_id')}>
          <option value="">모든 구역</option>
          {zones.map((z) => <option key={z.id} value={z.id}>{z.name}</option>)}
        </select>
        <select aria-label="주 담당자" className={box} value={filters.assignee_id} onChange={setFilter('assignee_id')}>
          <option value="">모든 담당자</option>
          {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        <span className="flex items-center gap-1">
          발생일
          <input type="date" aria-label="발생일 시작" className={box} value={filters.date_from} max={filters.date_to || undefined} onChange={setFilter('date_from')} />
          ~
          <input type="date" aria-label="발생일 끝" className={box} value={filters.date_to} min={filters.date_from || undefined} onChange={setFilter('date_to')} />
        </span>
        {Object.values(filters).some(Boolean) && <button onClick={() => setFilters({ zone_id: '', assignee_id: '', date_from: '', date_to: '' })} className="text-sky-700 hover:underline">조건 지우기</button>}
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}
      {picked.length > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs">
          <span className="font-semibold">{picked.length}건 선택</span>
          <select aria-label="사용 시간" className="rounded border border-slate-300 px-2 py-1" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {[1, 2, 4, 8].map((h) => <option key={h} value={h}>{h}시간</option>)}
          </select>
          <button onClick={markInUse} className="rounded bg-sky-600 px-3 py-1 font-semibold text-white hover:bg-sky-700">사용 중으로 처리</button>
          <span className="text-slate-500">중요 구역은 한 건씩 처리합니다.</span>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-x-auto">
        <table className="w-full text-xs text-left">
          <thead className="bg-slate-50 text-slate-600 border-b border-slate-200">
            <tr>
              <th className="pl-4 py-2.5"><span className="sr-only">선택</span></th>
              <th className="px-4 py-2.5">단계</th>
              <th className="px-4 py-2.5">제목 / 세부</th>
              <th className="px-4 py-2.5">구역</th>
              <th className="px-4 py-2.5">조치 상태</th>
              <th className="px-4 py-2.5">담당자</th>
              <th className="px-4 py-2.5">발생 시각 (KST)</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.length === 0 ? (
              <tr><td colSpan={7} className="px-4 py-10 text-center text-slate-400">해당 조건의 알림이 없습니다.</td></tr>
            ) : (
              rows.map((ev) => (
                <tr key={ev.id} className="hover:bg-slate-50">
                  <td className="pl-4 py-2.5">
                    {canPick(ev) && (
                      <input
                        type="checkbox"
                        aria-label={`${ev.title} 선택`}
                        checked={picked.includes(ev.id)}
                        onChange={(e) => setPicked(e.target.checked ? [...picked, ev.id] : picked.filter((id) => id !== ev.id))}
                      />
                    )}
                  </td>
                  <td className="px-4 py-2.5"><AlertBadge level={ev.alert_level} /></td>
                  <td className="px-4 py-2.5">
                    <Link to={`/alerts/${ev.id}`} className="font-bold text-slate-900 hover:text-sky-600 hover:underline">{ev.title}</Link>
                    <div className="flex gap-1 mt-0.5 text-[10px]">
                      {ev.is_provisional_alert && <span className="rounded bg-red-50 border border-red-200 px-1 text-red-700">잠정</span>}
                      {ev.inspection_verdict === 'BOUNDARY' && <span className="rounded bg-amber-50 border border-amber-200 px-1 text-amber-700">걸침(위반 제외)</span>}
                      {VERDICT_LABELS[ev.absence_subtype || ev.inspection_verdict] && <span className="rounded bg-slate-100 px-1 text-slate-700">{VERDICT_LABELS[ev.absence_subtype || ev.inspection_verdict]}</span>}
                      {ev.recurrence && <span className="rounded bg-violet-50 border border-violet-200 px-1 text-violet-700">재발 {ev.recurrence.count}번째</span>}
                      {ev.remind_count > 0 && <span className="rounded bg-orange-50 border border-orange-200 px-1 text-orange-700">재알림 {ev.remind_count}회{ev.escalated_at ? ' · 상급자 알림' : ''}</span>}
                      {ev.pending_approval_request_id && <span className="rounded bg-purple-50 border border-purple-200 px-1 text-purple-700">결재 대기</span>}
                      {ev.calibration_missing && <span className="rounded bg-red-100 px-1 text-red-800">미보정</span>}
                    </div>
                  </td>
                  <td className="px-4 py-2.5">{ev.zone_name}</td>
                  <td className="px-4 py-2.5"><StatusBadge status={ev.action_status} /><div className="mt-0.5 text-[10px]"><Handled ev={ev} /></div></td>
                  <td className="px-4 py-2.5">{ev.primary_assignee || '-'}</td>
                  <td className="px-4 py-2.5 text-slate-500">{formatKST(ev.opened_at)}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function AlertDetailPage() {
  const { eventId } = useParams();
  const [data, setData] = useState<any | null>(null);
  const [imgTab, setImgTab] = useState<'overlay' | 'raw' | 'recheck'>('overlay');
  const [actionText, setActionText] = useState('');
  const [photo, setPhoto] = useState<File | null>(null);
  const photoInput = useRef<HTMLInputElement>(null);
  const [reason, setReason] = useState('IN_USE');
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    if (!eventId) return;
    setData(await apiFetch(`/events/${eventId}`));
  }

  useEffect(() => {
    load();
  }, [eventId]);
  useLiveReload(() => load().catch(() => {}), (u) => u.data?.event_id === eventId || u.type === 'approval.updated');

  async function doPost(path: string, body?: any) {
    setMsg(null);
    try {
      const r = await apiFetch(path, { method: 'POST', body: body instanceof FormData ? body : body ? JSON.stringify(body) : undefined });
      setMsg(r.message || '처리 완료되었습니다.');
      setActionText('');
      load();
      return true;
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
      return false;
    }
  }

  async function saveAction() {
    if (!photo) return doPost(`/events/${eventId}/actions`, { content: actionText || '현장 정리 조치 진행' });
    const form = new FormData();
    form.append('content', actionText);
    form.append('file', photo);
    if (await doPost(`/events/${eventId}/action-photo`, form)) {
      setPhoto(null);
      if (photoInput.current) photoInput.current.value = '';
    }
  }

  if (!data) return <div className="text-xs text-slate-500">불러오는 중...</div>;
  const ev = data.event;
  const locked = ev.can_handle === false;
  const assetId = imgTab === 'overlay' ? data.evidence.overlay_asset_id : imgTab === 'raw' ? data.evidence.raw_asset_id : data.evidence.recheck_asset_id;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <AlertBadge level={ev.alert_level} />
          <h1 className="text-lg font-bold text-slate-900">{ev.title}</h1>
          <StatusBadge status={ev.action_status} />
          {ev.is_provisional_alert && <span className="rounded bg-red-100 px-2 py-0.5 text-[11px] font-bold text-red-800">잠정</span>}
          <span className="text-xs"><Handled ev={ev} /></span>
          {ev.remind_count > 0 && <span className="rounded bg-orange-50 border border-orange-200 px-1.5 text-[11px] text-orange-700">재알림 {ev.remind_count}회{ev.escalated_at ? ' · 상급자 알림' : ''}</span>}
        </div>
        <Link to="/alerts" className="text-xs font-medium text-sky-600 hover:underline">← 목록으로</Link>
      </div>

      {ev.recurrence && (
        <div className="rounded-lg bg-violet-50 border border-violet-200 px-3 py-2 text-xs text-violet-900">
          <b>조치 뒤 재발 {ev.recurrence.count}번째</b>입니다. 종결한 같은 문제가 다시 생겼습니다. <Link to={`/alerts/${ev.recurrence.last_event_id}`} className="font-medium text-sky-600 hover:underline">앞의 알림 보기</Link> ({formatKST(ev.recurrence.last_resolved_at)} 종결)
        </div>
      )}
      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <div className="grid lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-3">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2">
            <div className="flex items-center justify-between text-xs">
              <div className="flex gap-1">
                {([['overlay', '오버레이'], ['raw', '원본(640)'], ['recheck', '재확인(1080+)']] as const).map(([k, lbl]) => (
                  <button key={k} onClick={() => setImgTab(k)} className={`px-2.5 py-1 rounded font-medium ${imgTab === k ? 'bg-slate-800 text-white' : 'bg-slate-100 text-slate-600'}`}>{lbl}</button>
                ))}
              </div>
              <button disabled={locked} onClick={() => doPost(`/events/${ev.id}/recheck`)} className="rounded border border-slate-300 px-2.5 py-1 font-medium hover:bg-slate-50 disabled:opacity-40">수동 재확인 요청</button>
            </div>
            <AuthImage assetId={assetId} alt={ev.title} />
            <div className="text-xs text-slate-600">{ev.summary}</div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-slate-800 mb-2">알림 발송 이력 (notification_deliveries)</h2>
            <div className="space-y-1 text-xs">
              {data.deliveries.length === 0 ? <div className="text-slate-400">발송 이력 없음</div> : data.deliveries.map((d: any, i: number) => (
                <div key={i} className="flex justify-between border-b border-slate-100 py-1">
                  <span><strong>{d.channel}</strong> · {d.status} {d.error_message ? `(${d.error_message})` : ''}</span>
                  <span className="text-slate-500">{formatKST(d.sent_at)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="space-y-3">
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2.5 text-xs">
            <h2 className="text-sm font-bold text-slate-800">확인 · 원인 · 조치 · 결재 종결</h2>
            {locked && <p className="text-slate-600">맡은 구역의 알림이 아니어서 보기만 할 수 있습니다. 처리할 일이 있으면 구역 담당자나 관리자에게 알려 주세요.</p>}
            {!locked && <>
            <div className="flex gap-2">
              <button onClick={() => doPost(`/events/${ev.id}/ack`)} className="flex-1 rounded-lg bg-sky-600 py-2 font-semibold text-white">알림 확인 (ACK)</button>
            </div>

            <div className="pt-2 border-t border-slate-100 space-y-1.5">
              <label className="block font-semibold text-slate-700">담당자 원인 선택</label>
              <select className="w-full rounded border border-slate-300 px-2 py-1.5" value={reason} onChange={(e) => setReason(e.target.value)}>
                <option value="IN_USE">사용 중 (2시간. 중요 구역과 우선 확인은 최대 30분)</option>
                <option value="MOVING_WORK">이동 작업 중 (2시간. 중요 구역과 우선 확인은 최대 30분)</option>
                <option value="MISPLACED_VIOLATION">정위치 이탈/위반 확정</option>
                <option value="FALSE_POSITIVE">오탐 확정 요청 (F-15 결재 상신)</option>
                <option value="UNVERIFIABLE">확인 불가</option>
              </select>
              <button onClick={() => doPost(`/events/${ev.id}/verdict`, { human_reason: reason, valid_hours: 2 })} className="w-full rounded bg-slate-800 py-1.5 font-semibold text-white">원인 저장 / 오탐 결재 상신</button>
            </div>

            <div className="pt-2 border-t border-slate-100 space-y-1.5">
              <textarea rows={2} className="w-full rounded border border-slate-300 px-2 py-1.5" placeholder="조치 내용 및 사후 처리 입력" value={actionText} onChange={(e) => setActionText(e.target.value)} />
              <label className="block text-slate-700">조치한 뒤의 사진 (선택)
                <input ref={photoInput} type="file" accept="image/jpeg,image/png,image/webp" className="mt-0.5 block w-full" onChange={(e) => setPhoto(e.target.files?.[0] || null)} />
              </label>
              <button onClick={saveAction} className="w-full rounded border border-slate-300 py-1.5 font-semibold">조치 기록 저장</button>
              <button onClick={() => doPost(`/events/${ev.id}/resolve`, { note: actionText || '조치 완료 후 종결 요청' })} className="w-full rounded bg-emerald-600 py-1.5 font-semibold text-white">
                {ev.alert_level === 'PRIORITY' ? '우선 확인 종결 결재 상신 (F-15)' : '종결 처리'}
              </button>
            </div>
            </>}
          </div>

          {data.actions.some((a: any) => a.action_type !== 'ACK') && (
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-800 mb-2">조치 기록</h2>
              <div className="space-y-3 text-xs">
                {data.actions.filter((a: any) => a.action_type !== 'ACK').map((a: any) => (
                  <div key={a.id} className="space-y-1">
                    <div className="text-slate-800">{a.content}</div>
                    <div className="text-[10px] text-slate-500">{a.actor} · {formatKST(a.created_at)}</div>
                    {a.photo_asset_id && <AuthImage assetId={a.photo_asset_id} alt="조치한 뒤의 사진" />}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <h2 className="text-sm font-bold text-slate-800 mb-2">상태 전이 타임라인</h2>
            <div className="space-y-2 text-xs">
              {data.history.map((h: any, idx: number) => (
                <div key={idx} className="border-l-2 border-sky-400 pl-2.5">
                  <div className="font-semibold">{h.from_status || 'START'} → {h.to_status}</div>
                  <div className="text-slate-600">{h.note} · {h.actor}</div>
                  <div className="text-[10px] text-slate-400">{formatKST(h.changed_at)}</div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
