import { fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import ExtinguishersPage from '../pages/ExtinguishersPage';
import { parseExtinguisherComparison } from '../lib/extinguisherComparison';

vi.mock('../lib/api', () => ({ apiFetch: vi.fn() }));
import { apiFetch } from '../lib/api';

const image = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aF1sAAAAASUVORK5CYII=';
const result = {
  image,
  example: true,
  extinguisherAbsent: true,
  models: {
    YOLO26s: [{ box: [0.1, 0.2, 0.3, 0.4], confidence: 0.8 }],
    'RF-DETR': [{ box: [0.4, 0.3, 0.7, 0.8], confidence: 0.5 }],
  },
};

function renderPage() {
  render(<MemoryRouter><ExtinguishersPage /></MemoryRouter>);
}

function selectJson(value: unknown) {
  const file = new File([], 'comparison.json', { type: 'application/json' });
  Object.defineProperty(file, 'text', { value: async () => JSON.stringify(value) });
  fireEvent.change(screen.getByLabelText('결과 JSON'), { target: { files: [file] } });
}

beforeEach(() => {
  vi.mocked(apiFetch).mockReset().mockResolvedValue([]);
  vi.stubGlobal('Image', class { decode = () => Promise.resolve(); });
});

afterEach(() => vi.unstubAllGlobals());

describe('소화기 화면', () => {
  it('등록 프로필과 구역 알림을 표시하고 개별 상태와 점검 시각을 미확인으로 남긴다', async () => {
    vi.mocked(apiFetch).mockImplementation(async (path) => {
      if (path === '/zones') return [{ id: 'z1', name: 'A 구역', is_active: true }];
      if (path === '/zones/z1') return { objects: [
        { id: 'o1', label: '벽면 소화기', model_class_name: 'fire_extinguisher', expected_qty: 2, is_active: true },
        { id: 'o2', label: '말통', model_class_name: 'jerrycan', is_active: true },
      ] };
      if (path === '/events?tab=action_required') return [{ zone_id: 'z1' }, { zone_id: 'z2' }];
      throw new Error('Unexpected request');
    });
    renderPage();
    expect(await screen.findByText('벽면 소화기 (기준 2대)')).toBeVisible();
    expect(screen.getByRole('link', { name: 'A 구역' })).toHaveAttribute('href', '/sectors/z1');
    expect(screen.getByText('있음 (1건)')).toBeVisible();
    expect(screen.getAllByText('미확인')).toHaveLength(3);
    expect(screen.queryByText('말통')).toBeNull();
  });

  it('같은 사진에 박스를 표시하고 임계값과 오탐 의심 집계를 함께 갱신한다', async () => {
    renderPage();
    selectJson(result);
    expect(await screen.findByText('예시 데이터')).toBeVisible();
    const yolo = within(screen.getByRole('article', { name: 'YOLO26s' }));
    const rf = within(screen.getByRole('article', { name: 'RF-DETR' }));
    expect(yolo.getByRole('img')).toHaveAttribute('src', image);
    expect(rf.getByRole('img')).toHaveAttribute('src', image);
    expect(yolo.getByText('80.0%')).toBeVisible();
    expect(rf.getByText('탐지 · 탐지 수 1 · 오탐 의심 1')).toBeVisible();
    expect(yolo.getByRole('img').nextElementSibling).toHaveStyle({ left: '10%', top: '20%' });
    fireEvent.change(screen.getByRole('slider'), { target: { value: '60' } });
    expect(rf.getByText('미탐지 · 탐지 수 0 · 오탐 의심 0')).toBeVisible();
    expect(rf.queryByText('50.0%')).toBeNull();
    expect(yolo.getByText('오탐 의심', { selector: 'td' })).toBeVisible();
  });

  it('미검토 후보를 구분하고 잘못된 파일을 선택하면 이전 비교를 지운다', async () => {
    renderPage();
    selectJson({ ...result, extinguisherAbsent: false });
    expect(await screen.findAllByText('미검토', { selector: 'td' })).toHaveLength(2);
    selectJson({ ...result, models: { YOLO26s: [] } });
    expect(await screen.findByRole('alert')).toHaveTextContent('결과 JSON을 읽을 수 없습니다');
    expect(screen.queryByRole('article')).toBeNull();
  });

  it('역전된 박스와 범위를 벗어난 신뢰도를 거부한다', () => {
    for (const invalid of [
      { box: [0.4, 0.2, 0.1, 0.4], confidence: 0.8 },
      { box: [0.1, 0.2, 0.3, 0.4], confidence: 1.2 },
    ]) {
      expect(() => parseExtinguisherComparison(JSON.stringify({
        ...result, models: { YOLO26s: [invalid], 'RF-DETR': [] },
      }))).toThrow();
    }
  });
});
