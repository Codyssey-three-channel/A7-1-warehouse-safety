// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/pages/DashboardPage.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { useEffect, useState } from 'react';
import { Link, useOutletContext } from 'react-router-dom';
import { Activity, AlertOctagon, ArrowRight, CameraOff, CheckSquare } from 'lucide-react';
import { apiFetch, formatKST } from '../lib/api';
import { useLiveReload } from '../lib/live';
import { PLANNED } from '../lib/labels';
import { AlertBadge, DemoControlBar, StatusBadge } from '../components/Common';

export default function DashboardPage() {
  const { refreshBadges } = useOutletContext<{ refreshBadges: () => void }>();
  const [facs, setFacs] = useState<any[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [cams, setCams] = useState<any[]>([]);
  const [inbox, setInbox] = useState<any[]>([]);

  async function load() {
    const [f, e, c, i] = await Promise.all([
      apiFetch<any[]>('/facilities'),
      apiFetch<any[]>('/events?tab=action_required'),
      apiFetch<any[]>('/cameras'),
      apiFetch<any[]>('/approvals?tab=inbox'),
    ]);
    setFacs(f);
    setEvents(e);
    setCams(c);
    setInbox(i);
    refreshBadges();
  }

  useEffect(() => {
    load();
  }, []);
  useLiveReload(() => load().catch(() => {}), (u) => u.type.startsWith('event.') || u.type === 'camera.health');

  const prio = events.filter((e) => e.alert_level === 'PRIORITY').length;
  const review = events.filter((e) => e.alert_level === 'NEEDS_REVIEW').length;
  const caution = events.filter((e) => e.alert_level === 'CAUTION').length;
  const movedCams = cams.filter((c) => c.moved_since);
  const offlineCams = cams.filter((c) => c.health?.status === 'OFFLINE');

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-slate-900">초기 대시보드</h1>
          <p className="text-xs text-slate-500">실시간 안전 알림(SSE), 구역 상태, 장치 헬스 및 미결재 현황</p>
        </div>
        <button onClick={load} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50">
          새로고침
        </button>
      </div>

      <DemoControlBar onRan={load} showCameras />

      {offlineCams.length > 0 && (
        <div className="rounded-xl bg-slate-800 text-amber-200 border border-amber-400/50 px-4 py-3 flex items-center gap-3 text-sm">
          <CameraOff className="h-5 w-5 shrink-0 text-amber-400" />
          <div>
            <strong>점검 불가(INSPECTION_UNAVAILABLE):</strong>{' '}
            {offlineCams.map((c) => `${c.name} (${c.health?.error_detail || '응답 없음'})`).join(', ')}
            <span className="ml-2 text-xs text-slate-300">— 정상 건수에 합산되지 않습니다.</span>
          </div>
        </div>
      )}

      {movedCams.length > 0 && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <strong>카메라가 움직인 것 같습니다:</strong>{' '}
          {movedCams.map((c, i) => <span key={c.id}>{i > 0 && ', '}<Link to={`/cameras/${c.id}/calibration`} className="font-semibold underline">{c.name}</Link></span>)}
          <span className="ml-2 text-xs">구역 판정이 틀릴 수 있습니다. 카메라를 다시 맞추세요.</span>
        </div>
      )}

      <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
        {[
          { label: '우선 확인', val: prio, cls: 'border-red-200 bg-red-50 text-red-800', icon: AlertOctagon },
          { label: '확인 필요', val: review, cls: 'border-orange-200 bg-orange-50 text-orange-800', icon: Activity },
          { label: '주의 (걸침/보충)', val: caution, cls: 'border-amber-200 bg-amber-50 text-amber-800', icon: Activity },
          { label: '점검 불가 카메라', val: offlineCams.length, cls: 'border-slate-300 bg-slate-100 text-slate-800', icon: CameraOff },
          { label: '결재 대기', val: inbox.length, cls: 'border-sky-200 bg-sky-50 text-sky-800', icon: CheckSquare },
        ].map((k) => {
          const Icon = k.icon;
          return (
            <div key={k.label} className={`rounded-xl border p-4 shadow-sm ${k.cls}`}>
              <div className="flex items-center justify-between text-xs font-medium opacity-80">
                <span>{k.label}</span>
                <Icon className="h-4 w-4" />
              </div>
              <div className="mt-1 text-3xl font-extrabold">{k.val}</div>
            </div>
          );
        })}
      </div>

      <div className="grid lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 space-y-3">
          {facs.map((f) => (
            <div key={f.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="text-sm font-bold text-slate-800 mb-2">{f.name}</div>
              {f.lines.map((ln: any) => (
                <div key={ln.id} className="mb-3 last:mb-0">
                  <div className="text-xs font-semibold text-slate-500 mb-2">{ln.name}</div>
                  <div className="grid sm:grid-cols-2 gap-3">
                    {ln.zones.map((z: any) => {
                      const zEvs = events.filter((e) => e.zone_id === z.id);
                      const hasPrio = zEvs.some((e) => e.alert_level === 'PRIORITY');
                      return (
                        <Link
                          key={z.id}
                          to={`/sectors/${z.id}`}
                          className={`block rounded-xl border p-3.5 transition hover:shadow-md ${
                            hasPrio
                              ? 'border-red-300 bg-red-50/40'
                              : zEvs.length > 0
                              ? 'border-amber-300 bg-amber-50/40'
                              : 'border-slate-200 bg-slate-50/40'
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-sm text-slate-900">{z.name}</span>
                            {z.is_priority_safety && (
                              <span className="rounded bg-red-600 px-1.5 py-0.5 text-[10px] font-bold text-white">24h 우선</span>
                            )}
                          </div>
                          <div className="text-xs text-slate-500 mt-0.5">{z.camera_name}</div>
                          <div className="mt-2.5 flex items-center justify-between text-xs">
                            {zEvs.length > 0 ? (
                              <span className="font-semibold text-red-700">조치 필요 {zEvs.length}건</span>
                            ) : z.planned ? (
                              <span className="font-semibold text-slate-600">{PLANNED[z.planned]}</span>
                            ) : (
                              <span className="font-semibold text-emerald-700">정상</span>
                            )}
                            <span className="inline-flex items-center gap-0.5 text-sky-600 font-medium">
                              상세 <ArrowRight className="h-3 w-3" />
                            </span>
                          </div>
                        </Link>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          ))}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm flex flex-col">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-bold text-slate-800">실시간 안전 알림 피드</h2>
            <Link to="/alerts" className="text-xs font-medium text-sky-600 hover:underline">전체 보기</Link>
          </div>
          <div className="space-y-2.5 flex-1 overflow-y-auto max-h-96">
            {events.length === 0 ? (
              <div className="py-10 text-center text-xs text-slate-400">현재 조치 필요한 안전 알림이 없습니다.</div>
            ) : (
              events.slice(0, 8).map((ev) => (
                <Link
                  key={ev.id}
                  to={`/alerts/${ev.id}`}
                  className="block rounded-lg border border-slate-200 p-3 hover:border-sky-400 hover:bg-sky-50/30 transition"
                >
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <AlertBadge level={ev.alert_level} />
                    <StatusBadge status={ev.action_status} />
                  </div>
                  <div className="text-xs font-bold text-slate-900">{ev.title}</div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-slate-500">
                    <span>{ev.zone_name} · 반복 {ev.occurrence_count}회{ev.remind_count > 0 && ` · 재알림 ${ev.remind_count}회`}</span>
                    <span>{formatKST(ev.last_seen_at)}</span>
                  </div>
                </Link>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
