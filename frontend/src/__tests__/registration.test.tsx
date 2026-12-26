import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ApprovalDiff from '../components/ApprovalDiff';
import { RegisterObjectPage } from '../pages/SectorPages';
import { ObjectEditor, RuleEditor, ZoneCreatePage } from '../pages/ZoneEditors';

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
    render(<ObjectEditor detail={null} object={{ id: 'o1', importance: 'NORMAL', expected_qty: 3, max_qty: null, is_hazardous: false, safety_margin_cm: null }} onDone={done} />);
    const send = screen.getByText('변경 결재 올리기') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText('중요도'), { target: { value: 'HIGH' } });
    fireEvent.change(screen.getByLabelText(/최소 수량/), { target: { value: '' } });
    fireEvent.click(send);
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(calls).toEqual([{ path: '/api/v1/objects/o1', method: 'PATCH', body: { importance: 'HIGH', expected_qty: null } }]);
  });

  it('구역 규칙에서 점검 주기를 바꾼다', async () => {
    const calls = mockApi();
    const done = vi.fn();
    const rule = { id: 'r1', rule_type: 'ABSENCE_WATCH', target_classes_json: [], check_interval_sec: 30, safety_margin_cm: 0, boundary_tolerance_cm: 10, violation_alert_sec: 60, sustained_alert_sec: 1800, cooldown_sec: 600, check_other_items: false };
    render(<RuleEditor detail={{ zone: { id: 'z1', is_priority_safety: false } }} rule={rule} onDone={done} />);
    fireEvent.change(screen.getByLabelText(/점검 주기/), { target: { value: '60' } });
    fireEvent.click(screen.getByText('변경 결재 올리기'));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(calls).toEqual([{ path: '/api/v1/zones/z1/rules/r1', method: 'PATCH', body: { check_interval_sec: 60 } }]);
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

  it('빛이 다른 기준 사진을 더하는 결재는 번호가 아니라 사진으로 보여 준다', async () => {
    mockApi();
    render(<ApprovalDiff req={{ id: 'r', target_id: 'c', draft_payload_json: {}, diff: { ref_extra_ids_json: { before: ['a1'], after: ['a1', 'a2'] } } }} />);
    expect(await screen.findByText('새로 더하는 사진')).toBeTruthy();
    expect(screen.getByText('지금 쓰는 사진')).toBeTruthy();
    expect(screen.queryByText(/a2/)).toBeNull();
  });

  it('결재 화면은 바뀌는 값을 말로 보여 준다', async () => {
    mockApi();
    render(<ApprovalDiff req={{ id: 'r', target_id: 'z', draft_payload_json: {}, diff: { assignments: { before: [], after: [{ user_id: 'u1', role: 'PRIMARY' }] }, max_qty: { before: null, after: 5 } } }} />);
    expect(await screen.findByText('담당 가(주 담당자)')).toBeTruthy();
    expect(screen.getByText('최대 수량')).toBeTruthy();
  });

  it('사진에서 찾은 윤곽을 끌어 고친 모양으로 올린다', async () => {
    const calls: { path: string; body: any }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (path: string, init: RequestInit = {}) => {
      if (init.method) calls.push({ path, body: JSON.parse(String(init.body)) });
      const data = path.endsWith('/segment-preview') ? { polygon: [[10, 10], [50, 10], [50, 50]], prompt_ko: '맞나요?' }
        : path.endsWith('/zones') ? [{ id: 'z1' }] : { zone: { id: 'z1', name: '소화기 앞' }, latest_raw_asset_id: 'a1' };
      return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    render(<MemoryRouter initialEntries={['/zones/z1/register']}><Routes><Route path="/zones/:zoneId/register" element={<RegisterObjectPage />} /></Routes></MemoryRouter>);
    const svg = await screen.findByTestId('point-picker');
    svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1280, height: 720 }) as DOMRect;
    fireEvent.click(svg, { clientX: 30, clientY: 20 });
    fireEvent.pointerDown(await screen.findByTestId('handle-1'));
    fireEvent(svg, new MouseEvent('pointermove', { bubbles: true, clientX: 90, clientY: 5 }));
    fireEvent.pointerUp(svg);
    fireEvent.click(svg, { clientX: 90, clientY: 5 }); // 끌어다 놓을 때 나는 클릭으로 윤곽을 다시 찾지 않는다
    fireEvent.change(screen.getByLabelText('물체명'), { target: { value: '소화기' } });
    fireEvent.click(screen.getByText('등록 결재 올리기'));
    await waitFor(() => expect(calls.length).toBe(2));
    expect(calls[0].body).toEqual({ asset_id: 'a1', point_x: 30, point_y: 20 });
    expect(calls[1].body).toMatchObject({ seg_mask_json: [[10, 10], [90, 5], [50, 50]], registration_mode: 'SEGMENTED', photo_asset_id: 'a1' });
  });

  it('목록에 없는 물건은 윤곽을 골라야 물체명을 종류로 올리고, 등록한 물체에는 다른 면을 더한다', async () => {
    const calls: { path: string; method: string; body: any }[] = [];
    vi.stubGlobal('fetch', vi.fn(async (path: string, init: RequestInit = {}) => {
      if (init.method) calls.push({ path, method: init.method, body: JSON.parse(String(init.body)) });
      const data = path.endsWith('/segment-preview') ? { polygon: [[10, 10], [50, 10], [50, 50]], prompt_ko: '맞나요?' }
        : path.endsWith('/zones') ? [{ id: 'z1' }]
          : init.method ? { look_note: '무늬나 글자가 적어' }
            : { zone: { id: 'z1', name: '비상구' }, latest_raw_asset_id: 'a1', objects: [{ id: 'o1', label: '파란 공구함', is_active: true }] };
      return new Response(JSON.stringify(data), { status: 200, headers: { 'Content-Type': 'application/json' } });
    }));
    render(<MemoryRouter initialEntries={['/zones/z1/register']}><Routes><Route path="/zones/:zoneId/register" element={<RegisterObjectPage />} /></Routes></MemoryRouter>);
    const svg = await screen.findByTestId('point-picker');
    svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1280, height: 720 }) as DOMRect;
    fireEvent.change(screen.getByLabelText('물체명'), { target: { value: '청소 카트' } });
    fireEvent.change(screen.getByLabelText('종류'), { target: { value: '__new__' } });
    const send = screen.getByText('등록 결재 올리기') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.click(svg, { clientX: 30, clientY: 20 });
    await waitFor(() => expect(send.disabled).toBe(false));
    fireEvent.click(send);
    expect(await screen.findByText(/무늬나 글자가 적어/)).toBeTruthy();
    expect(calls[1]).toMatchObject({ path: '/api/v1/zones/z1/objects', body: { model_class_name: '청소 카트', photo_asset_id: 'a1', seg_mask_json: [[10, 10], [50, 10], [50, 50]] } });

    fireEvent.change(screen.getByLabelText('등록할 것'), { target: { value: 'o1' } });
    fireEvent.click(svg, { clientX: 30, clientY: 20 });
    await waitFor(() => expect((screen.getByText('모습 더하기 결재 올리기') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText('모습 더하기 결재 올리기'));
    await waitFor(() => expect(calls.length).toBe(4));
    expect(calls[3]).toEqual({ path: '/api/v1/objects/o1', method: 'PATCH', body: { photo_asset_id: 'a1', look_polygon: [[10, 10], [50, 10], [50, 50]], reason: '다른 면의 모습 더하기' } });
  });
});
