// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/lib/api.ts (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
const TOKEN_KEY = 'safety_cv_access_token';
const REFRESH_KEY = 'safety_cv_refresh_token';
const USER_KEY = 'safety_cv_user';

export interface UserInfo {
  id: string;
  email: string;
  name: string;
  site_id: string;
  site_name?: string;
  timezone?: string;
  roles: string[];
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_KEY);
}

export function getSavedUser(): UserInfo | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as UserInfo;
  } catch {
    return null;
  }
}

export function saveSession(token: string, user: UserInfo, refreshToken?: string | null): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
  if (refreshToken) {
    localStorage.setItem(REFRESH_KEY, refreshToken);
  }
}

export function clearSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_KEY);
  localStorage.removeItem(USER_KEY);
}

let inflightRefresh: Promise<string | null> | null = null;

async function tryRefreshAccessToken(): Promise<string | null> {
  const rt = getRefreshToken();
  if (!rt) return null;
  if (!inflightRefresh) {
    inflightRefresh = (async () => {
      try {
        const resp = await fetch('/api/v1/auth/refresh', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ refresh_token: rt }),
        });
        if (!resp.ok) return null;
        const data = await resp.json();
        if (typeof data?.access_token === 'string' && data.access_token) {
          localStorage.setItem(TOKEN_KEY, data.access_token);
          if (typeof data?.refresh_token === 'string' && data.refresh_token) {
            localStorage.setItem(REFRESH_KEY, data.refresh_token);
          }
          return data.access_token;
        }
        return null;
      } catch {
        return null;
      } finally {
        inflightRefresh = null;
      }
    })();
  }
  return inflightRefresh;
}

export async function apiFetch<T = any>(
  path: string,
  init: RequestInit = {},
  _retried = false,
): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers || {});
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json');
  }
  const resp = await fetch(`/api/v1${path}`, { ...init, headers });
  if (resp.status === 401 && path !== '/auth/login' && path !== '/auth/refresh') {
    if (!_retried) {
      const nextToken = await tryRefreshAccessToken();
      if (nextToken) {
        return apiFetch<T>(path, init, true);
      }
    }
    clearSession();
    window.location.href = '/login';
    throw new Error('로그인이 필요합니다.');
  }
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const err = await resp.json();
      if (typeof err.detail === 'string') msg = err.detail;
      else if (Array.isArray(err.detail)) msg = '입력한 값이 올바르지 않습니다.';
    } catch {
      // ignore
    }
    throw new Error(msg);
  }
  return resp.json() as Promise<T>;
}

/** 시간대가 없는 시각은 UTC다. SQLite를 쓰면 서버가 시간대 없이 보낸다. */
function toDate(iso: string): Date {
  return new Date(/T.*(Z|[+-]\d\d:?\d\d)$/.test(iso) || !iso.includes('T') ? iso : `${iso}Z`);
}

export function formatKST(iso?: string | null): string {
  if (!iso) return '-';
  try {
    return new Intl.DateTimeFormat('ko-KR', {
      timeZone: 'Asia/Seoul',
      year: '2-digit',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
    }).format(toDate(iso));
  } catch {
    return iso;
  }
}

/** 한국 시간의 날짜 (YYYY-MM-DD). 날짜 입력 칸에 넣는다. */
export function kstDate(at: Date | string = new Date()): string {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Seoul' }).format(typeof at === 'string' ? toDate(at) : at);
}

/** 값이 있는 조건만 주소에 붙인다. */
export function query(params: Record<string, string>): string {
  return new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString();
}

export const ROLE_LABELS: Record<string, string> = {
  SITE_ADMIN: '시스템 관리자',
  FIELD_MANAGER: '현장 관리자',
  SAFETY_OFFICER: '안전 담당자',
  ZONE_ASSIGNEE: '구역 담당자',
  VIEWER: '열람 전용',
};

export const DOC_TYPE_LABELS: Record<string, string> = {
  ACTION_CLOSE: '우선 확인 종결',
  FALSE_POSITIVE: '오탐 확정',
  REPORT_OFFICIAL: '공식 보고서 확정',
  SECTOR_CHANGE: '섹터·구역 변경',
  OBJECT_CHANGE: '물체 등록·변경',
  RULE_CALIB_CHANGE: '규칙·보정 변경',
  SCHEDULE_CHANGE: '운영 시간표 변경',
  POLICY_CHANGE: '알림 정책·결재선 변경',
  CAMERA_CHANGE: '카메라 설정 변경',
  ASSIGNMENT_CHANGE: '담당자 지정 변경',
  LLM_CONFIG: 'LLM 설정 초안',
};
