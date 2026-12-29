// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/components/Layout.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { useEffect, useState } from 'react';
import { NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  AlertTriangle,
  Bot,
  Camera,
  CheckSquare,
  FileBarChart2,
  FireExtinguisher,
  GraduationCap,
  LayoutDashboard,
  LogOut,
  MapPin,
  Settings,
  ShieldCheck,
  Sliders,
} from 'lucide-react';
import { apiFetch, clearSession, getRefreshToken, getSavedUser, getToken, ROLE_LABELS, type UserInfo } from '../lib/api';
import { announce } from '../lib/live';
import { useRuntime } from '../lib/runtime';

export default function Layout() {
  const navigate = useNavigate();
  const runtime = useRuntime();
  const [user, setUser] = useState<UserInfo | null>(getSavedUser());
  const [sseState, setSseState] = useState<'connected' | 'reconnecting'>('reconnecting');
  const [inboxCount, setInboxCount] = useState(0);
  const [priorityCount, setPriorityCount] = useState(0);
  const [gapCount, setGapCount] = useState(0);
  const [clock, setClock] = useState('');
  const [firstZoneId, setFirstZoneId] = useState('');
  const [firstCamId, setFirstCamId] = useState('');
  const [toast, setToast] = useState<string | null>(null);

  async function refreshBadges() {
    try {
      const [inbox, evs, zones, cams] = await Promise.all([
        apiFetch<any[]>('/approvals?tab=inbox'),
        apiFetch<any[]>('/events?tab=action_required'),
        apiFetch<any[]>('/zones'),
        apiFetch<any[]>('/cameras'),
      ]);
      setInboxCount(inbox.length);
      setPriorityCount(evs.filter((e) => e.alert_level === 'PRIORITY').length);
      if (zones[0]) setFirstZoneId(zones[0].id);
      if (cams[0]) setFirstCamId(cams[0].id);
    } catch {
      // handled in apiFetch
    }
  }

  function refreshGaps() {
    apiFetch('/llm/glossary').then((g) => setGapCount(g.gaps?.length ?? 0)).catch(() => {});
  }

  useEffect(() => {
    refreshGaps();
    apiFetch<UserInfo>('/auth/me').then(setUser).catch(() => {});
    refreshBadges();

    const timer = setInterval(() => {
      setClock(
        new Intl.DateTimeFormat('ko-KR', {
          timeZone: 'Asia/Seoul',
          hour: '2-digit',
          minute: '2-digit',
          second: '2-digit',
          hour12: false,
        }).format(new Date()),
      );
    }, 1000);

    const token = getToken();
    let es: EventSource | null = null;
    if (token) {
      es = new EventSource(`/api/v1/events/stream?token=${encodeURIComponent(token)}`);
      es.onopen = () => setSseState('connected');
      es.onmessage = (ev) => {
        try {
          const parsed = JSON.parse(ev.data);
          announce(parsed);
          if (parsed.type === 'connected') {
            setSseState('connected');
          } else if (parsed.type === 'event.created' || parsed.type === 'event.escalated') {
            setToast(`[실시간] ${parsed.data?.title || '안전 알림 갱신'}`);
            setTimeout(() => setToast(null), 5000);
            refreshBadges();
          } else if (parsed.type === 'event.reminded') {
            setToast(`[다시 알림] ${parsed.data?.title || '처리되지 않은 알림'}`);
            setTimeout(() => setToast(null), 5000);
          } else if (parsed.type === 'digest.daily') {
            setToast(`처리되지 않은 알림이 ${parsed.data?.count}건 있습니다`);
            setTimeout(() => setToast(null), 5000);
          } else if (parsed.type === 'glossary.missing') {
            setToast(`사전에 없는 말: ${parsed.data?.terms?.join(', ')}. 질문 조회 화면에서 뜻을 추가해 주세요`);
            setTimeout(() => setToast(null), 5000);
            refreshGaps();
          } else if (parsed.type === 'glossary.updated') {
            refreshGaps();
          } else if (parsed.type === 'approval.updated' || parsed.type === 'event.updated') {
            refreshBadges();
          }
        } catch {
          // ignore
        }
      };
      es.onerror = () => setSseState('reconnecting');
    }

    return () => {
      clearInterval(timer);
      if (es) es.close();
    };
  }, []);

  function handleLogout() {
    const refresh_token = getRefreshToken();
    apiFetch('/auth/logout', {
      method: 'POST',
      body: JSON.stringify(refresh_token ? { refresh_token } : {}),
    }).catch(() => {});
    clearSession();
    navigate('/login');
  }

  const roles = user?.roles || [];
  const hasAnyRole = (...allowed: string[]) =>
    roles.length === 0 ? false : allowed.some((r) => roles.includes(r));

  const allNavItems = [
    { to: '/', label: '대시보드', icon: LayoutDashboard, end: true, visible: true },
    { to: `/sectors/${firstZoneId || 'default'}`, label: '섹터 상세', icon: MapPin, visible: true },
    {
      to: `/cameras/${firstCamId || 'default'}/calibration`,
      label: '카메라·바닥 거리 보정',
      icon: Camera,
      visible: hasAnyRole('SITE_ADMIN', 'FIELD_MANAGER', 'SAFETY_OFFICER'),
    },
    {
      to: `/zones/${firstZoneId || 'default'}/register`,
      label: '물체 등록',
      icon: Sliders,
      visible: hasAnyRole('SITE_ADMIN', 'FIELD_MANAGER', 'SAFETY_OFFICER', 'ZONE_ASSIGNEE'),
    },
    { to: '/alerts', label: '안전 알림 목록', icon: AlertTriangle, badge: priorityCount, visible: true },
    { to: '/extinguishers', label: '소화기 상태·탐지 비교', icon: FireExtinguisher, visible: true },
    { to: '/approvals', label: '전자결재함 (F-15)', icon: CheckSquare, badge: inboxCount, visible: true },
    {
      to: '/approvals/admin',
      label: '결재 템플릿·대결',
      icon: ShieldCheck,
      visible: hasAnyRole('SITE_ADMIN', 'FIELD_MANAGER', 'SAFETY_OFFICER', 'ZONE_ASSIGNEE'),
    },
    { to: '/reports', label: '보고서 (F-10)', icon: FileBarChart2, visible: true },
    { to: '/training', label: '교육·개선 (F-11)', icon: GraduationCap, visible: true },
    { to: '/assistant', label: '질문 조회 (F-12)', icon: Bot, badge: gapCount, visible: true },
    {
      to: '/admin',
      label: '관리·감사 로그',
      icon: Settings,
      visible: hasAnyRole('SITE_ADMIN', 'FIELD_MANAGER', 'SAFETY_OFFICER'),
    },
  ];
  const navItems = allNavItems.filter((item) => item.visible);

  return (
    <div className="min-h-screen flex bg-slate-100">
      <aside className="no-print w-60 shrink-0 bg-slate-900 text-slate-200 flex flex-col">
        <div className="px-4 py-4 border-b border-slate-800 flex items-center gap-2.5">
          <div className="h-8 w-8 rounded-lg bg-amber-400 text-slate-900 flex items-center justify-center font-black text-sm">
            5S
          </div>
          <div>
            <div className="text-sm font-bold text-white leading-tight">안전선 CV 점검</div>
            <div className="text-[11px] text-slate-400">MVP v1.4 · 온프레미스</div>
          </div>
        </div>

        <nav className="flex-1 p-2.5 space-y-1 overflow-y-auto">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.label}
                to={item.to}
                end={item.end}
                className={({ isActive }) =>
                  `flex items-center justify-between rounded-lg px-3 py-2 text-xs font-medium transition ${
                    isActive
                      ? 'bg-sky-600 text-white'
                      : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                  }`
                }
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4 shrink-0" />
                  {item.label}
                </span>
                {item.badge !== undefined && item.badge > 0 && (
                  <span className="rounded-full bg-red-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
                    {item.badge}
                  </span>
                )}
              </NavLink>
            );
          })}
        </nav>

        <div className="p-3 border-t border-slate-800 text-xs">
          <div className="font-semibold text-white truncate">{user?.name}</div>
          <div className="text-[11px] text-slate-400 mb-2">
            {(user?.roles || []).map((r) => ROLE_LABELS[r] || r).join(', ')}
          </div>
          <button
            onClick={handleLogout}
            className="w-full flex items-center justify-center gap-1.5 rounded-md bg-slate-800 px-2.5 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
          >
            <LogOut className="h-3.5 w-3.5" /> 로그아웃
          </button>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="no-print h-13 bg-white border-b border-slate-200 px-5 flex items-center justify-between shrink-0">
          <div className="flex items-center gap-3 text-sm">
            <span className="font-bold text-slate-800">{user?.site_name || '현장 안전선 점검'}</span>
            {runtime.mode === 'demo' ? (
              <span className="rounded bg-amber-100 border border-amber-300 px-2 py-0.5 text-[10px] font-bold text-amber-900">
                DEMO · 모의 시뮬레이션
              </span>
            ) : (
              <span className="rounded bg-emerald-100 border border-emerald-300 px-2 py-0.5 text-[10px] font-bold text-emerald-900">
                LIVE · 운영 환경
              </span>
            )}
            <span className="text-xs text-slate-500">KST {clock}</span>
          </div>
          <div className="flex items-center gap-3 text-xs">
            <span className="inline-flex items-center gap-1.5 font-medium text-slate-600">
              <span
                className={`h-2 w-2 rounded-full ${
                  sseState === 'connected' ? 'bg-emerald-500' : 'bg-amber-500 animate-pulse'
                }`}
              />
              SSE {sseState === 'connected' ? '실시간 연결됨' : '재연결 중'}
            </span>
            <span className="rounded-full bg-red-50 border border-red-200 px-2.5 py-0.5 text-red-700 font-semibold">
              우선 확인 {priorityCount}
            </span>
            <span className="rounded-full bg-amber-50 border border-amber-200 px-2.5 py-0.5 text-amber-700 font-semibold">
              결재 대기 {inboxCount}
            </span>
          </div>
        </header>

        {toast && (
          <div className="fixed bottom-14 right-5 z-50 rounded-lg bg-slate-900 text-white px-4 py-2.5 text-xs shadow-lg border border-amber-400">
            {toast}
          </div>
        )}

        <main className="flex-1 p-5 overflow-y-auto">
          <Outlet context={{ user, refreshBadges }} />
        </main>

        <footer className="no-print bg-slate-50 border-t border-slate-200 px-5 py-2 text-[11px] text-slate-500 flex justify-between">
          <span>※ 본 시스템의 자동 스냅샷 점검은 법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.</span>
          <span>알림 사진 30일, 보고서에 인용한 사진 최대 1년(사업장 방침), 보고서 PDF 3년 보관</span>
        </footer>
      </div>
    </div>
  );
}
