import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { DemoControlBar } from '../components/Common';
import { RuntimeProvider } from '../lib/runtime';
import { createMockFetch } from './mocks/mockFetch';

const calls: string[] = [];

beforeEach(() => {
  calls.length = 0;
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
  const mock = createMockFetch({
    '/api/v1/system/mode': { body: { mode: 'demo', demo_features_enabled: true } },
    '/api/v1/demo/cameras': {
      body: {
        cameras: [{ key: 'exit', name: 'CAM-01', video: 'normal.mp4', until_sec: 10 }, { key: 'tools', name: 'CAM-02', video: 'tools.mp4', until_sec: 10 }],
        scenarios: { 'UC-01': { camera: 'exit', video: 'box.mp4', start_sec: 20, at_sec: 30 } },
      },
    },
    '/api/v1/demo/run/UC-01': { body: { verdict: 'VIOLATION_CANDIDATE', observations: 2 } },
    '/api/v1/demo/run/UC-08': { body: { verdict: 'INSPECTION_UNAVAILABLE', observations: 1 } },
  });
  vi.stubGlobal('fetch', (input: RequestInfo | URL) => {
    calls.push(String(input));
    return mock(input);
  });
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const ran = () => calls.filter((c) => c.includes('/demo/run/'));

async function open() {
  render(<RuntimeProvider><DemoControlBar onRan={() => {}} showCameras /></RuntimeProvider>);
  return (await screen.findByLabelText('CAM-01 영상')) as HTMLVideoElement;
}

it('영상이 사건 장면에 이르면 한 번만 판정한다', async () => {
  expect((await open()).getAttribute('src')).toContain('normal.mp4');
  fireEvent.click(screen.getByText('UC-01 비상구 막힘'));
  const video = screen.getByLabelText('CAM-01 영상') as HTMLVideoElement;
  expect(video.getAttribute('src')).toContain('box.mp4');
  fireEvent.loadedMetadata(video);
  expect(video.currentTime).toBe(20);
  fireEvent.timeUpdate(video);
  expect(ran()).toHaveLength(0);
  video.currentTime = 30;
  fireEvent.timeUpdate(video);
  fireEvent.timeUpdate(video);
  await screen.findByText(/VIOLATION_CANDIDATE/);
  expect(ran()).toHaveLength(1);
  expect(screen.getByText('판정한 장면')).toBeInTheDocument();
});

it('영상 파일이 없어도 판정은 한다', async () => {
  await open();
  fireEvent.click(screen.getByText('UC-01 비상구 막힘'));
  fireEvent.error(screen.getByLabelText('CAM-01 영상'));
  await waitFor(() => expect(ran()).toHaveLength(1));
  expect(screen.getByText('영상을 틀 수 없습니다')).toBeInTheDocument();
});

it('카메라 장애는 그 카메라를 신호 없음으로 바꾼다', async () => {
  await open();
  fireEvent.click(screen.getByText('UC-08 카메라 장애'));
  expect(await screen.findByText('신호 없음')).toBeInTheDocument();
  expect(screen.queryByLabelText('CAM-02 영상')).not.toBeInTheDocument();
});
