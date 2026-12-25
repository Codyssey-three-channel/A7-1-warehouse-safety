import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import SafetyLine from '../components/SafetyLine';
import VideoCheck from '../components/VideoCheck';
import { marginAt, marginLine } from '../lib/floor';
import { marginSide } from '../pages/ZoneEditors';

afterEach(() => vi.unstubAllGlobals());

const flat = [[0.5, 0, 0], [0, 0.5, 0], [0, 0, 1]]; // 사진의 2픽셀이 1cm
const zone = [[400, 300], [800, 300], [800, 500], [400, 500]]; // 200cm x 100cm
// 서버의 compute_homography([(500,300),(780,300),(1100,700),(180,700)], 300, 400)와 같은 값
const tilted = [[-1.5, -1.2, 1110], [0, -4.6, 1380], [0, -0.008, 1]];

describe('안전 거리 계산', () => {
  it('구역 밖을 누르면 선까지의 거리를 cm로 준다', () => {
    expect(marginAt(flat, zone, [900, 400], false)).toBe(50);
    expect(marginAt(flat, zone, [860, 580], false)).toBe(50); // 모서리에서 30, 40cm
    expect(marginAt(flat, zone, [600, 400], false)).toBe(0);
    expect(marginAt(flat, zone, [420, 400], true)).toBe(10);
    expect(marginAt(flat, zone, [9000, 400], false)).toBe(1000);
  });

  it('그린 선의 모든 점이 그 거리에 있고, 구역을 어느 방향으로 찍어도 같다', () => {
    for (const poly of [zone, [...zone].reverse()]) {
      for (const [cm, inward] of [[50, false], [20, true]] as const) {
        const line = marginLine(flat, poly, cm, inward);
        expect(line.length).toBeGreaterThan(20);
        for (const p of line) expect(Math.abs(marginAt(flat, poly, p, inward)! - cm)).toBeLessThanOrEqual(1);
      }
    }
    expect(marginLine(flat, zone, 60, true)).toEqual([]); // 폭 100cm 구역의 안쪽 60cm
  });

  it('비스듬히 찍은 사진에서도 그린 선이 그 거리에 있고, 지평선 너머는 재지 않는다', () => {
    const poly = [[520, 400], [760, 400], [820, 500], [460, 500]];
    for (const p of marginLine(tilted, poly, 40, false)) expect(Math.abs(marginAt(tilted, poly, p, false)! - 40)).toBeLessThanOrEqual(1);
    expect(marginAt(tilted, poly, [600, 10], false)).toBeNull();
  });

  it('쓰임에 따라 재는 쪽이 다르다', () => {
    expect(marginSide('KEEP_OUT', false)).toBe('out');
    expect(marginSide('KEEP_IN', true)).toBe('in');
    expect(marginSide('KEEP_IN', false)).toBeNull();
    expect(marginSide('ABSENCE_WATCH', true)).toBeNull();
  });
});

describe('안전 거리 그리기', () => {
  it('끄는 동안 값이 바뀌고 손을 떼면 멈춘다', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(new Blob(['x']), { status: 200 })));
    const onCm = vi.fn();
    render(<SafetyLine photo={{ assetId: 'a1', polygon: zone, matrix: flat }} inward={false} cm="50" onCm={onCm} />);
    fireEvent.click(screen.getByText('안전 거리를 사진에서 그리기'));
    const svg = screen.getByTestId('point-picker');
    svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1280, height: 720 }) as DOMRect;
    expect(screen.getByTestId('safety-line')).toBeTruthy();
    const at = (type: string, x: number) => fireEvent(svg, new MouseEvent(type, { bubbles: true, clientX: x, clientY: 400 }));
    at('pointermove', 1000); // 누르지 않고 지나간 것은 무시한다
    at('pointerdown', 840);
    at('pointermove', 900);
    at('pointerup', 900);
    at('pointermove', 1000);
    expect(onCm.mock.calls.map((c) => c[0])).toEqual(['20', '50']);
  });

  it('바닥 거리 보정이 없으면 까닭을 알려 준다', () => {
    render(<SafetyLine photo={{ assetId: 'a1', polygon: zone, matrix: null }} inward={false} cm="" onCm={() => {}} />);
    expect(screen.getByText(/바닥 거리 보정을 하면/)).toBeTruthy();
  });
});

describe('영상 점검', () => {
  it('간격과 함께 올리고 사진마다 판정과 알림을 보여 준다', async () => {
    let sent: FormData | null = null;
    vi.stubGlobal('fetch', vi.fn(async (path: string, init: RequestInit = {}) => {
      if (!path.endsWith('/inspections/video')) return new Response(new Blob(['x']), { status: 200 });
      sent = init.body as FormData;
      return new Response(JSON.stringify({
        interval_sec: 5, other_view: true, event_ids: ['e1'],
        frames: [
          { sec: 0, inspection_id: 'i0', verdict: 'NORMAL', overlay_asset_id: 'o0', record_only: true },
          { sec: 65, inspection_id: 'i1', verdict: 'VIOLATION_CANDIDATE', overlay_asset_id: 'o1', record_only: false },
        ],
      }), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    const onDone = vi.fn();
    render(<MemoryRouter><VideoCheck cameraId="c1" onDone={onDone} /></MemoryRouter>);
    fireEvent.change(screen.getByLabelText(/영상 \(최대/), { target: { files: [new File(['v'], 'v.mp4', { type: 'video/mp4' })] } });
    fireEvent.change(screen.getByLabelText(/사진을 뽑는 간격/), { target: { value: '5' } });
    fireEvent.submit(screen.getByText('영상 점검').closest('form')!);
    const hit = await screen.findByText('1:05 이탈·막힘');
    expect(sent!.get('camera_id')).toBe('c1');
    expect(sent!.get('interval_sec')).toBe('5');
    expect(sent!.get('recorded_at')).toBeNull();
    expect(hit.getAttribute('aria-pressed')).toBe('true'); // 처음으로 문제가 보인 사진을 먼저 보여 준다
    expect(screen.getByText('알림 1 보기').getAttribute('href')).toBe('/alerts/e1');
    expect(screen.getByText(/다른 곳을 찍었습니다/)).toBeTruthy();
    expect(screen.getByText(/1장은 이미 점검한 사진보다/)).toBeTruthy();
    await waitFor(() => expect(onDone).toHaveBeenCalled());
  });
});
