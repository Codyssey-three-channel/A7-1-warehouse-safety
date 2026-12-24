import { render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RuntimeProvider } from '../lib/runtime';
import LoginPage from '../pages/LoginPage';
import { DemoControlBar } from '../components/Common';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('T-MODE-09 ~ T-MODE-11 Frontend Demo vs Production separation', () => {
  it('hides demo buttons, password hints, and DemoControlBar in production mode', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) => {
        if (url.includes('/system/mode')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              mode: 'production',
              demo_features_enabled: false,
              detector_backend: 'yolov8',
              segmenter_backend: 'mobilesam',
              llm_backend: 'ollama',
              storage_backend: 'minio',
              is_mock_ai: false,
            }),
          };
        }
        return { ok: false, status: 404, json: async () => ({ detail: 'Not found' }) };
      }),
    );

    render(
      <MemoryRouter>
        <RuntimeProvider>
          <LoginPage />
          <DemoControlBar onRan={() => {}} />
        </RuntimeProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/운영 환경/)).toBeInTheDocument();
    });
    expect(screen.queryByText(/시연용 빠른 로그인/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Safety2026!/)).not.toBeInTheDocument();
    expect(screen.queryByText(/UC-01 비상구 막힘/)).not.toBeInTheDocument();
  });

  it('shows demo quick-login fetched from API and DemoControlBar in demo mode', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockImplementation(async (url: string) => {
        if (url.includes('/system/mode')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              mode: 'demo',
              demo_features_enabled: true,
              detector_backend: 'mock',
              segmenter_backend: 'mock',
              llm_backend: 'mock',
              storage_backend: 'local',
              is_mock_ai: true,
            }),
          };
        }
        if (url.includes('/demo/accounts')) {
          return {
            ok: true,
            status: 200,
            json: async () => ({
              password: 'DemoOnlyPassword!',
              accounts: [
                { email: 'safety@local', label: '박안전', role: '안전 담당자 (검토/확정)', color: 'border-amber-300 bg-amber-50' },
              ],
            }),
          };
        }
        return { ok: false, status: 404, json: async () => ({ detail: 'Not found' }) };
      }),
    );

    render(
      <MemoryRouter>
        <RuntimeProvider>
          <LoginPage />
          <DemoControlBar onRan={() => {}} />
        </RuntimeProvider>
      </MemoryRouter>,
    );

    await waitFor(() => {
      expect(screen.getByText(/시연용 빠른 로그인/)).toBeInTheDocument();
      expect(screen.getByText(/UC-01 비상구 막힘/)).toBeInTheDocument();
    });
    expect(screen.getByText(/박안전 \(safety@local\)/)).toBeInTheDocument();
  });
});
