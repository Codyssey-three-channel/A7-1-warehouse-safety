// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/components/Common.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { useEffect, useState } from 'react';
import { AlertOctagon, AlertTriangle, HelpCircle, ImageOff, Play } from 'lucide-react';
import { apiFetch, formatKST, getToken } from '../lib/api';
import { useRuntime } from '../lib/runtime';
import { DemoCameras, type DemoCamera, type DemoPlay, type DemoScenario } from './DemoCameras';

export function AlertBadge({ level }: { level: string }) {
  if (level === 'PRIORITY') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-semibold text-red-800 border border-red-300">
        <AlertOctagon className="h-3.5 w-3.5" /> 우선 확인
      </span>
    );
  }
  if (level === 'NEEDS_REVIEW') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-orange-100 px-2.5 py-0.5 text-xs font-semibold text-orange-800 border border-orange-300">
        <HelpCircle className="h-3.5 w-3.5" /> 확인 필요
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2.5 py-0.5 text-xs font-semibold text-amber-800 border border-amber-300">
      <AlertTriangle className="h-3.5 w-3.5" /> 주의
    </span>
  );
}

const STATUS_MAP: Record<string, { label: string; cls: string }> = {
  ALERT_OPEN: { label: '열림', cls: 'bg-red-50 text-red-700 border-red-200' },
  ACKNOWLEDGED: { label: '확인됨', cls: 'bg-sky-50 text-sky-700 border-sky-200' },
  IN_PROGRESS: { label: '조치 중', cls: 'bg-indigo-50 text-indigo-700 border-indigo-200' },
  POST_ACTION_PENDING: { label: '정상 복귀, 사유 입력 대기', cls: 'bg-purple-50 text-purple-700 border-purple-200' },
  RESOLVED: { label: '종결', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  FALSE_POSITIVE: { label: '오탐 종결', cls: 'bg-slate-100 text-slate-700 border-slate-300' },
  PENDING: { label: '결재 대기', cls: 'bg-amber-50 text-amber-700 border-amber-200' },
  APPROVED: { label: '승인 완료', cls: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  REJECTED: { label: '반려', cls: 'bg-red-50 text-red-700 border-red-200' },
  WITHDRAWN: { label: '회수', cls: 'bg-slate-100 text-slate-600 border-slate-300' },
  WAITING: { label: '대기', cls: 'bg-slate-50 text-slate-500 border-slate-200' },
  ESCALATED: { label: '상위 승격됨', cls: 'bg-fuchsia-50 text-fuchsia-700 border-fuchsia-200' },
  NOTIFIED: { label: '참조 통보', cls: 'bg-cyan-50 text-cyan-700 border-cyan-200' },
  EVENT_ENDED: { label: '상황 종료', cls: 'bg-violet-50 text-violet-700 border-violet-200' },
  MANDATORY: { label: '필수 결재', cls: 'bg-red-50 text-red-700 border-red-200' },
  NOTIFY_ONLY: { label: '사후 통보', cls: 'bg-sky-50 text-sky-700 border-sky-200' },
  EXEMPT: { label: '결재 면제', cls: 'bg-slate-50 text-slate-600 border-slate-200' },
};

export function StatusBadge({ status }: { status: string }) {
  const s = STATUS_MAP[status] || { label: status, cls: 'bg-slate-100 text-slate-700 border-slate-200' };
  return (
    <span className={`inline-flex items-center rounded px-2 py-0.5 text-xs font-medium border ${s.cls}`}>
      {s.label}
    </span>
  );
}

/** 누가 언제 처리했나. 여러 사람이 같은 알림을 받아도 처리됐는지 알 수 있다. */
export function Handled({ ev }: { ev: any }) {
  if (!ev.handled) return <span className="text-slate-500">아직 확인한 사람 없음</span>;
  const done = ['RESOLVED', 'FALSE_POSITIVE'].includes(ev.action_status);
  return <span className={done ? 'font-semibold text-emerald-700' : 'text-slate-600'}>{done ? '해결됨 · ' : ''}{ev.handled.by} · {formatKST(ev.handled.at)}</span>;
}

export function AuthImage({
  assetId,
  alt,
  className = 'w-full rounded-lg border border-slate-200',
  path = assetId ? `/assets/${assetId}/content` : null,
}: {
  assetId?: string | null;
  path?: string | null;
  alt: string;
  className?: string;
}) {
  const [url, setUrl] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    let objUrl: string | null = null;
    if (!path) {
      setUrl(null);
      return;
    }
    setExpired(false);
    setFailed(null);
    const token = getToken();
    fetch(`/api/v1${path}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    })
      .then(async (resp) => {
        if (!active) return;
        if (resp.status === 410) {
          setExpired(true);
          return;
        }
        if (!resp.ok) {
          const detail = await resp.json().then((b) => b.detail, () => null);
          if (active) setFailed(typeof detail === 'string' ? detail : '사진을 불러오지 못했습니다.');
          return;
        }
        const blob = await resp.blob();
        objUrl = URL.createObjectURL(blob);
        if (active) setUrl(objUrl);
      })
      .catch(() => {});
    return () => {
      active = false;
      if (objUrl) URL.revokeObjectURL(objUrl);
    };
  }, [path]);

  if (failed) return <div className="rounded-lg bg-slate-100 p-4 text-xs text-red-700">{failed}</div>;
  if (expired) {
    return (
      <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-100 py-12 text-slate-500">
        <ImageOff className="h-8 w-8 mb-2" />
        <span className="text-sm font-medium">보관 기간이 지나 지워진 사진</span>
        <span className="text-xs">SHA-256 해시 및 통계 메타데이터는 보존됩니다.</span>
      </div>
    );
  }
  if (!url) {
    return (
      <div className="flex items-center justify-center rounded-lg bg-slate-100 py-12 text-xs text-slate-400">
        이미지 불러오는 중...
      </div>
    );
  }
  return <img src={url} alt={alt} className={className} />;
}

/** 시연 버튼. showCameras면 카메라 영상을 함께 틀고, 사건이 일어난 장면에서 판정한다. */
export function DemoControlBar({ onRan, showCameras = false }: { onRan: () => void; showCameras?: boolean }) {
  const runtime = useRuntime();
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [demo, setDemo] = useState<{ cameras: DemoCamera[]; scenarios: Record<string, DemoScenario> } | null>(null);
  const [plays, setPlays] = useState<Record<string, DemoPlay & { id: number }>>({});
  const [lost, setLost] = useState<string | null>(null);
  const on = runtime.demo_features_enabled && showCameras;

  useEffect(() => {
    if (on) apiFetch<any>('/demo/cameras').then((d) => setDemo(d?.cameras ? d : null), () => {});
  }, [on]);

  if (!runtime.demo_features_enabled) {
    return null;
  }
  const scenarios = [
    { code: 'UC-01', label: 'UC-01 비상구 막힘', cls: 'bg-red-600 hover:bg-red-700 text-white' },
    { code: 'UC-03-HAZMAT', label: 'UC-03 위험물 적치', cls: 'bg-red-700 hover:bg-red-800 text-white' },
    { code: 'UC-03-CLEAR', label: '해소 검증(사후대기)', cls: 'bg-purple-600 hover:bg-purple-700 text-white' },
    { code: 'UC-04', label: 'UC-04 소화기 부재', cls: 'bg-orange-600 hover:bg-orange-700 text-white' },
    { code: 'UC-05-LOW', label: 'UC-05 말통 2/3', cls: 'bg-amber-500 hover:bg-amber-600 text-white' },
    { code: 'UC-05-ZERO', label: 'UC-05 말통 0/3', cls: 'bg-red-700 hover:bg-red-800 text-white' },
    { code: 'UC-06', label: 'UC-06 경계 걸침', cls: 'bg-amber-500 hover:bg-amber-600 text-white' },
    { code: 'UC-07', label: 'UC-07 재확인 불가', cls: 'bg-orange-600 hover:bg-orange-700 text-white' },
    { code: 'UC-08', label: 'UC-08 카메라 장애', cls: 'bg-slate-700 hover:bg-slate-800 text-white' },
    { code: 'CLEAR-CAM2', label: 'CAM-02 정상 복구', cls: 'bg-emerald-600 hover:bg-emerald-700 text-white' },
  ];

  function start(code: string) {
    const scenario = demo?.scenarios[code];
    if (!scenario) {
      if (code === 'UC-08') setLost('tools');
      trigger(code);
      return;
    }
    setBusy(code);
    setMsg('영상을 틀고 있습니다. 사건이 일어난 장면에서 판정합니다.');
    setLost((c) => (c === scenario.camera ? null : c));
    setPlays((p) => ({ ...p, [scenario.camera]: { ...scenario, code, id: (p[scenario.camera]?.id ?? 0) + 1 } }));
  }

  async function trigger(code: string) {
    setBusy(code);
    setMsg(null);
    try {
      const res = await apiFetch(`/demo/run/${code}`, { method: 'POST' });
      const shots = res.observations > 1 ? ` (${res.observations}회 연속 관측)` : '';
      setMsg(`[${code}] 실행 완료${shots} → 판정: ${res.verdict || res.observation_status || 'OK'}`);
      onRan();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="no-print rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
      {on && demo && <DemoCameras cameras={demo.cameras} plays={plays} lost={lost} onReached={trigger} />}
      <div className="flex flex-wrap items-center gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-bold text-slate-700 mr-2">
          <Play className="h-3.5 w-3.5 text-sky-600" /> 시연 시나리오 트리거:
        </span>
        {scenarios.map((s) => (
          <button
            key={s.code}
            disabled={busy !== null}
            onClick={() => start(s.code)}
            className={`rounded-md px-2.5 py-1 text-xs font-medium transition disabled:opacity-50 ${s.cls}`}
          >
            {busy === s.code ? '실행 중...' : s.label}
          </button>
        ))}
      </div>
      {msg && <p className="mt-2 text-xs font-medium text-sky-700">{msg}</p>}
    </div>
  );
}
