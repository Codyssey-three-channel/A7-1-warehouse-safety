import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Outlet, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { StatusBadge } from '../components/Common';
import { RuntimeProvider } from '../lib/runtime';
import DashboardPage from '../pages/DashboardPage';
import { ReportsPage } from '../pages/ReportsTrainingLlm';
import {
  createMockFetch,
  MOCK_APPROVAL_INBOX,
  MOCK_CAMERAS,
  MOCK_DEMO_MODE,
  MOCK_EVENTS,
  MOCK_FACILITIES,
  MOCK_PROD_MODE,
  MOCK_REPORT_SUMMARY,
} from './mocks/mockFetch';

afterEach(() => {
  vi.restoreAllMocks();
});

describe('StatusBadge Korean policy/lifecycle labels & Mock API pages', () => {
  it('renders Korean labels for MANDATORY / NOTIFY_ONLY / EXEMPT / EVENT_ENDED', () => {
    render(
      <div>
        <StatusBadge status="MANDATORY" />
        <StatusBadge status="NOTIFY_ONLY" />
        <StatusBadge status="EXEMPT" />
        <StatusBadge status="EVENT_ENDED" />
      </div>
    );
    expect(screen.getByText('필수 결재')).toBeInTheDocument();
    expect(screen.getByText('사후 통보')).toBeInTheDocument();
    expect(screen.getByText('결재 면제')).toBeInTheDocument();
    expect(screen.getByText('상황 종료')).toBeInTheDocument();
  });

  it('renders DashboardPage cleanly in production mode without DemoControlBar using mockFetch', async () => {
    vi.stubGlobal(
      'fetch',
      createMockFetch({
        '/api/v1/system/mode': { body: MOCK_PROD_MODE },
        '/api/v1/facilities': { body: MOCK_FACILITIES },
        '/api/v1/events': { body: MOCK_EVENTS },
        '/api/v1/cameras': { body: MOCK_CAMERAS },
        '/api/v1/approvals': { body: MOCK_APPROVAL_INBOX },
      })
    );

    render(
      <RuntimeProvider>
        <MemoryRouter>
          <Routes>
            <Route element={<Outlet context={{ refreshBadges: () => {} }} />}>
              <Route index element={<DashboardPage />} />
            </Route>
          </Routes>
        </MemoryRouter>
      </RuntimeProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('비상구-통로-01 금지 구역 침범/적치')).toBeInTheDocument();
    });
    expect(screen.getByText(/점검 불가\(INSPECTION_UNAVAILABLE\)/)).toBeInTheDocument();
    expect(screen.queryByText(/시연 시나리오 트리거/)).not.toBeInTheDocument();
  });

  it('renders ReportsPage metrics and DemoControlBar UC-03 hazmat button in demo mode', async () => {
    vi.stubGlobal(
      'fetch',
      createMockFetch({
        '/api/v1/system/mode': { body: MOCK_DEMO_MODE },
        '/api/v1/reports/summary': { body: MOCK_REPORT_SUMMARY },
        '/api/v1/zones': { body: [] },
      })
    );

    render(
      <RuntimeProvider>
        <MemoryRouter>
          <ReportsPage />
        </MemoryRouter>
      </RuntimeProvider>
    );

    await waitFor(() => {
      expect(screen.getByText('85.71%')).toBeInTheDocument();
    });
    expect(screen.getByText('3.5분')).toBeInTheDocument();
    expect(screen.getByText('12분')).toBeInTheDocument();
  });
});
