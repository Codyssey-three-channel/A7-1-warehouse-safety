import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Layout from '../components/Layout';
import { apiFetch, clearSession, saveSession } from '../lib/api';
import { RuntimeProvider } from '../lib/runtime';
import { MOCK_PROD_MODE } from './mocks/mockFetch';

afterEach(() => {
  clearSession();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('apiFetch /auth/refresh & Layout RBAC nav filtering', () => {
  it('retries request once with refreshed access token on 401 before failing', async () => {
    saveSession(
      'expired-access',
      { id: 'u1', email: 'safety@local', name: '박안전', site_id: 's1', roles: ['SAFETY_OFFICER'] },
      'valid-refresh-token',
    );

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === '/api/v1/auth/refresh') {
        return new Response(JSON.stringify({ access_token: 'fresh-access-token', token_type: 'bearer' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      const auth = new Headers(init?.headers).get('Authorization');
      if (auth === 'Bearer expired-access') {
        return new Response(JSON.stringify({ detail: 'expired' }), { status: 401 });
      }
      if (auth === 'Bearer fresh-access-token') {
        return new Response(JSON.stringify({ ok: true, id: 'u1' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response('unexpected', { status: 500 });
    });
    vi.stubGlobal('fetch', fetchMock);

    const res = await apiFetch<{ ok: boolean }>('/auth/me');
    expect(res.ok).toBe(true);
    expect(localStorage.getItem('safety_cv_access_token')).toBe('fresh-access-token');
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it.each(['VIEWER', 'ZONE_ASSIGNEE'])('hides admin/write navigation links for VIEWER role', async (role) => {
    class MockEventSource {
      onopen: (() => void) | null = null;
      onmessage: ((ev: MessageEvent) => void) | null = null;
      onerror: (() => void) | null = null;
      close() {}
    }
    vi.stubGlobal('EventSource', MockEventSource);
    saveSession('tok', {
      id: 'v1',
      email: 'viewer@local',
      name: '정열람',
      site_id: 's1',
      site_name: '데모 공장',
      roles: [role],
    });

    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.includes('/api/v1/system/mode')) {
          return new Response(JSON.stringify(MOCK_PROD_MODE), { status: 200 });
        }
        if (url.includes('/api/v1/auth/me')) {
          return new Response(
            JSON.stringify({
              id: 'v1',
              email: 'viewer@local',
              name: '정열람',
              site_id: 's1',
              site_name: '데모 공장',
              roles: [role],
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify([]), { status: 200 });
      }),
    );

    render(
      <RuntimeProvider>
        <MemoryRouter>
          <Routes>
            <Route element={<Layout />}>
              <Route index element={<div>홈 컨텐츠</div>} />
            </Route>
          </Routes>
        </MemoryRouter>
      </RuntimeProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText('대시보드')).toBeInTheDocument();
    });
    expect(screen.getByText('보고서 (F-10)')).toBeInTheDocument();
    expect(screen.queryByText('카메라·4점 보정')).not.toBeInTheDocument();
    expect(screen.queryByText('물체 등록·세그멘테이션')).not.toBeInTheDocument();
    expect(!!screen.queryByText('결재 템플릿·대결')).toBe(role === 'ZONE_ASSIGNEE'); // 구역 담당자도 대리 결재를 맡긴다
    expect(screen.queryByText('관리·감사 로그')).not.toBeInTheDocument();
  });
});
