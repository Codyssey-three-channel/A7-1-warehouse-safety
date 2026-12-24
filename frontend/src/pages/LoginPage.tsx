// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/pages/LoginPage.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { FormEvent, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { ShieldAlert, ShieldCheck } from 'lucide-react';
import { apiFetch, saveSession } from '../lib/api';
import { useRuntime } from '../lib/runtime';

interface DemoAccount {
  email: string;
  label: string;
  role: string;
  color: string;
}

export default function LoginPage() {
  const navigate = useNavigate();
  const runtime = useRuntime();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [demoAccounts, setDemoAccounts] = useState<DemoAccount[]>([]);
  const [demoPassword, setDemoPassword] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!runtime.demo_features_enabled) {
      setDemoAccounts([]);
      setDemoPassword('');
      return;
    }
    let active = true;
    fetch('/api/v1/demo/accounts')
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (!active || !data) return;
        setDemoAccounts(Array.isArray(data.accounts) ? data.accounts : []);
        setDemoPassword(typeof data.password === 'string' ? data.password : '');
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, [runtime.demo_features_enabled]);

  async function doLogin(targetEmail: string, targetPw: string) {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email: targetEmail, password: targetPw }),
      });
      saveSession(res.access_token, res.user, res.refresh_token);
      navigate('/');
    } catch (err: any) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    doLogin(email, password);
  }

  const isDemo = runtime.mode === 'demo' && runtime.demo_features_enabled;

  return (
    <div className="min-h-screen bg-slate-900 flex items-center justify-center p-4">
      <div className="w-full max-w-4xl grid md:grid-cols-2 rounded-2xl bg-white shadow-2xl overflow-hidden">
        <div className="bg-slate-800 text-slate-100 p-8 flex flex-col justify-between">
          <div>
            {isDemo ? (
              <div className="inline-flex items-center gap-2 rounded-full bg-amber-400/20 text-amber-300 px-3 py-1 text-xs font-semibold mb-4">
                <ShieldAlert className="h-4 w-4" /> DEMO 모의 시뮬레이션 v1.4
              </div>
            ) : (
              <div className="inline-flex items-center gap-2 rounded-full bg-emerald-400/20 text-emerald-300 px-3 py-1 text-xs font-semibold mb-4">
                <ShieldCheck className="h-4 w-4" /> 운영 환경 (Production)
              </div>
            )}
            <h1 className="text-2xl font-bold leading-snug mb-3">
              현장 안전선 CV 점검 시스템
            </h1>
            <p className="text-sm text-slate-300 leading-relaxed">
              3정5S 구역 준수 기록, 3단계 안전 알림, 4점 바닥 Homography 실측 판정,
              4-eyes 공통 전자결재(F-15), 질문 조회를 통합 지원합니다.
            </p>
          </div>
          <div className="mt-8 rounded-lg bg-slate-900/70 p-3.5 text-xs text-slate-300 space-y-1">
            <div>
              • 실행 모드: {isDemo ? 'DEMO (합성 장면·모의 어댑터)' : `LIVE (${runtime.detector_backend}/${runtime.llm_backend})`}
            </div>
            <div>• 보안: 로그인 5회 실패 시 15분 자동 잠금 (Q36)</div>
            <div>• ※ 자동 스냅샷 점검은 법정 안전 점검을 대체하지 않습니다.</div>
          </div>
        </div>

        <div className="p-8">
          <h2 className="text-lg font-bold text-slate-800 mb-4">계정 로그인</h2>
          <form onSubmit={onSubmit} className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">이메일</label>
              <input
                type="email"
                autoComplete="username"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="name@company.com"
                required
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">비밀번호</label>
              <input
                type="password"
                autoComplete="current-password"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-sky-500 focus:outline-none"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
              />
            </div>
            {error && (
              <div className="rounded-lg bg-red-50 border border-red-200 px-3 py-2 text-xs text-red-700">
                {error}
              </div>
            )}
            <button
              disabled={loading}
              className="w-full rounded-lg bg-sky-600 py-2.5 text-sm font-semibold text-white hover:bg-sky-700 disabled:opacity-50"
            >
              {loading ? '로그인 중...' : '로그인'}
            </button>
          </form>

          {isDemo && demoAccounts.length > 0 && (
            <div className="mt-6 pt-5 border-t border-slate-200">
              <div className="text-xs font-semibold text-amber-800 mb-2">
                시연용 빠른 로그인 (DEMO 전용 · 운영 환경에서는 완전히 비활성화됨)
              </div>
              <div className="space-y-1.5">
                {demoAccounts.map((acc) => (
                  <button
                    key={acc.email}
                    type="button"
                    onClick={() => {
                      setEmail(acc.email);
                      setPassword(demoPassword);
                      doLogin(acc.email, demoPassword);
                    }}
                    className={`w-full flex items-center justify-between rounded-lg border px-3 py-1.5 text-xs hover:brightness-95 transition ${acc.color}`}
                  >
                    <span className="font-semibold text-slate-800">
                      {acc.label} ({acc.email})
                    </span>
                    <span className="text-slate-600">{acc.role}</span>
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
