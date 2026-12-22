import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ApprovalDiff from '../components/ApprovalDiff';
import { ObjectEditor, ZoneCreatePage } from '../pages/ZoneEditors';

const cams = [{ id: 'c1', name: '입구', photo_asset_id: 'a1', calibration: { mode: 'NONE' } }];
const users = [{ id: 'u1', name: '담당 가', is_active: true }];

function mockApi() {
  const calls: { path: string; method: string; body: any }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init: RequestInit = {}) => {
    if (init.method) calls.push({ path, method: init.method, body: JSON.parse(String(init.body)) });
    const data = path.endsWith('/cameras') ? cams : path.endsWith('/users') ? users : path.endsWith('/zones') && !init.method ? [] : {};
    return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe('등록과 변경', () => {
  it('물체는 고친 값만 결재로 올린다', async () => {
    const calls = mockApi();
    const done = vi.fn();
    render(<ObjectEditor object={{ id: 'o1', importance: 'NORMAL', expected_qty: 3, max_qty: null, is_hazardous: false, safety_margin_cm: null }} onDone={done} />);
    const send = screen.getByText('변경 결재 올리기') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('중요도'), { target: { value: 'HIGH' } });
    fireEvent.change(screen.getByLabelText(/최소 수량/), { target: { value: '' } });
    fireEvent.click(send);
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(calls).toEqual([{ path: '/api/v1/objects/o1', method: 'PATCH', body: { importance: 'HIGH', expected_qty: null } }]);
  });

  it('구역은 점 4개를 찍어야 올릴 수 있다', async () => {
    const calls = mockApi();
    render(<MemoryRouter><ZoneCreatePage /></MemoryRouter>);
    const svg = await screen.findByTestId('point-picker');
    svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 360 }) as DOMRect;
    fireEvent.change(screen.getByLabelText('구역 이름'), { target: { value: '소화기 앞' } });
    fireEvent.change(screen.getByLabelText('안전 거리(cm)'), { target: { value: '50' } });
    await screen.findByText('담당 가');
    fireEvent.change(screen.getByLabelText('주 담당자'), { target: { value: 'u1' } });
    fireEvent.click(screen.getByLabelText('종이 상자'));
    const send = screen.getByText('구역 등록 결재 올리기') as HTMLButtonElement;
    for (const [x, y] of [[10, 10], [100, 10], [100, 100]]) fireEvent.click(svg, { clientX: x, clientY: y });
    expect(send.disabled).toBe(true);
    fireEvent.click(svg, { clientX: 10, clientY: 100 });
    fireEvent.click(send);
    await waitFor(() => expect(calls.length).toBe(1));
    expect(calls[0].body).toMatchObject({ polygon_json: [[20, 20], [200, 20], [200, 200], [20, 200]], target_classes: ['cardboard_box'], safety_margin_cm: 50, assignee_user_id: 'u1' });
  });

  it('결재 화면은 바뀌는 값을 말로 보여 준다', async () => {
    mockApi();
    render(<ApprovalDiff req={{ id: 'r', target_id: 'z', draft_payload_json: {}, diff: { assignments: { before: [], after: [{ user_id: 'u1', role: 'PRIMARY' }] }, max_qty: { before: null, after: 5 } } }} />);
    expect(await screen.findByText('담당 가(주 담당자)')).toBeTruthy();
    expect(screen.getByText('최대 수량')).toBeTruthy();
  });
});
