import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ApprovalDiff from '../components/ApprovalDiff';
import DatasetUpload from '../components/DatasetUpload';
import { AuditLog, DelegationForm, DisposalManager, delegationState, PolicyEditor, TemplateEditor } from '../pages/AdminEditors';
import { formatKST, kstDate } from '../lib/api';
import { AlertDetailPage, AlertListPage } from '../pages/AlertPages';
import { ReportsPage, TrainingPage } from '../pages/ReportsTrainingLlm';

type Call = { path: string; method: string; body: any };

function mockApi(routes: Record<string, any> = {}) {
  const calls: Call[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, init: RequestInit = {}) => {
    const short = path.replace('/api/v1', '');
    calls.push({ path: short, method: init.method || 'GET', body: init.body instanceof FormData ? init.body : init.body ? JSON.parse(String(init.body)) : null });
    const key = Object.keys(routes).find((k) => short === k || short.startsWith(`${k}?`));
    const out = key ? routes[key] : [];
    return new Response(JSON.stringify(out.fail ? { detail: out.fail } : out), { status: out.fail ? 422 : 200, headers: { 'Content-Type': 'application/json' } });
  }));
  const sent = () => calls.filter((c) => c.method !== 'GET');
  return { calls, sent };
}
const change = (el: Element, value: string) => fireEvent.change(el, { target: { value } });

afterEach(() => vi.unstubAllGlobals());

it('시간대가 없는 시각도 한국 시간으로 보여 준다', () => {
  for (const t of ['2026-03-01T15:30:00', '2026-03-01T15:30:00Z', '2026-03-01T15:30:00+00:00', '2026-03-02T00:30:00.123456+09:00']) {
    expect(formatKST(t)).toMatch(/26\. 03\. 02\. (00|24):30:00/);
    expect(kstDate(t)).toBe('2026-03-02');
  }
});

describe('이슈 12·14·21~23·25·28·29 화면', () => {
  it('알림 목록은 구역, 담당자, 기간으로 거르고 조건을 지운다', async () => {
    const { calls } = mockApi({ '/zones': [{ id: 'z1', name: '비상구' }], '/users': [{ id: 'u1', name: '담당 가' }] });
    render(<MemoryRouter><AlertListPage /></MemoryRouter>);
    await screen.findByText('비상구');
    await screen.findByText('담당 가');
    change(screen.getByLabelText('구역'), 'z1');
    change(screen.getByLabelText('주 담당자'), 'u1');
    change(screen.getByLabelText('발생일 시작'), '2026-03-01');
    change(screen.getByLabelText('발생일 끝'), '2026-03-02');
    await waitFor(() => expect(calls.at(-1)!.path).toBe('/events?tab=action_required&zone_id=z1&assignee_id=u1&date_from=2026-03-01&date_to=2026-03-02'));
    fireEvent.click(screen.getByText('조건 지우기'));
    await waitFor(() => expect(calls.at(-1)!.path).toBe('/events?tab=action_required'));
  });

  it('보고서 사진에서 못 가린 얼굴을 직접 가리면 확인을 다시 받는다', async () => {
    const { calls, sent } = mockApi({ '/events': [{ id: 'e1', title: '막힘', opened_at: '2026-03-01T00:00:00Z' }], '/reports/submit-official': { approval_request_id: 'abcdefgh' } });
    render(<MemoryRouter><ReportsPage /></MemoryRouter>);
    fireEvent.click(await screen.findByText('사진 고르기'));
    fireEvent.click((await screen.findAllByLabelText(/막힘/))[0]);
    const checked = screen.getByLabelText(/얼굴이 보이지 않는 것을 확인했습니다/) as HTMLInputElement;
    fireEvent.click(checked);
    expect(checked.checked).toBe(true);
    fireEvent.click(screen.getByText('얼굴 직접 가리기'));
    const area = screen.getByTestId('face-draw-e1');
    area.setPointerCapture = () => {};
    area.getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 360 }) as DOMRect;
    const drag = (from: number[], to: number[]) => {
      fireEvent(area, new MouseEvent('pointerdown', { bubbles: true, clientX: from[0], clientY: from[1] }));
      fireEvent(area, new MouseEvent('pointerup', { bubbles: true, clientX: to[0], clientY: to[1] }));
    };
    drag([10, 10], [10, 10]); // 그냥 누른 것
    expect(checked.checked).toBe(true);
    drag([100, 80], [50, 20]); // 거꾸로 끌어도 된다
    expect(checked.checked).toBe(false);
    await waitFor(() => expect(calls.at(-1)!.path).toBe('/events/e1/blurred-photo?box=100,40,200,160'));
    fireEvent.click(checked);
    fireEvent.click(screen.getByText(/결재 상신/));
    await waitFor(() => expect(sent().length).toBe(1));
    expect(sent()[0].body).toMatchObject({ photo_event_ids: ['e1'], faces_checked: true, photo_boxes: { e1: [[100, 40, 200, 160]] } });
  });

  it('조치 사진은 내용과 함께 올린다', async () => {
    const detail = { event: { id: 'e1', title: '막힘', alert_level: 'CAUTION', action_status: 'ALERT_OPEN' }, evidence: {}, deliveries: [], history: [], actions: [{ id: 'a1', action_type: 'MITIGATE', content: '먼저 한 조치', actor: '담당 가', created_at: '2026-03-01T00:00:00Z' }] };
    const { sent } = mockApi({ '/events/e1': detail, '/events/e1/action-photo': { id: 'a2' } });
    render(<MemoryRouter initialEntries={['/alerts/e1']}><Routes><Route path="/alerts/:eventId" element={<AlertDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByText('먼저 한 조치')).toBeTruthy();
    change(screen.getByPlaceholderText(/조치 내용/), '상자를 옮겼다');
    fireEvent.change(screen.getByLabelText(/조치한 뒤의 사진/), { target: { files: [new File(['x'], 'after.jpg', { type: 'image/jpeg' })] } });
    fireEvent.click(screen.getByText('조치 기록 저장'));
    await waitFor(() => expect(sent().length).toBe(1));
    expect(sent()[0].path).toBe('/events/e1/action-photo');
    expect(sent()[0].body.get('content')).toBe('상자를 옮겼다');
    expect(sent()[0].body.get('file').name).toBe('after.jpg');
  });

  it('맡지 않은 구역의 알림은 보기만 한다', async () => {
    const event = { id: 'e1', title: '막힘', alert_level: 'CAUTION', action_status: 'ALERT_OPEN', can_handle: false };
    mockApi({ '/events/e1': { event, evidence: {}, deliveries: [], history: [], actions: [] }, '/events': [event] });
    const page = render(<MemoryRouter initialEntries={['/alerts/e1']}><Routes><Route path="/alerts/:eventId" element={<AlertDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByText(/보기만 할 수 있습니다/)).toBeTruthy();
    expect(screen.queryByText('조치 기록 저장')).toBeNull();
    expect((screen.getByText('수동 재확인 요청') as HTMLButtonElement).disabled).toBe(true);
    page.unmount();
    render(<MemoryRouter><AlertListPage /></MemoryRouter>);
    await screen.findByText('막힘');
    expect(screen.queryByLabelText('막힘 선택')).toBeNull();
  });

  it('조치 뒤 재발한 알림은 앞의 알림으로 갈 수 있다', async () => {
    const event = { id: 'e2', title: '또 막힘', alert_level: 'CAUTION', action_status: 'ALERT_OPEN', recurrence: { count: 2, last_event_id: 'e1', last_resolved_at: '2026-03-01T15:30:00Z' } };
    mockApi({ '/events/e2': { event, evidence: {}, deliveries: [], history: [], actions: [] }, '/events': [event] });
    const page = render(<MemoryRouter initialEntries={['/alerts/e2']}><Routes><Route path="/alerts/:eventId" element={<AlertDetailPage />} /></Routes></MemoryRouter>);
    expect(await screen.findByText('조치 뒤 재발 2번째')).toBeTruthy();
    expect(screen.getByText('앞의 알림 보기').getAttribute('href')).toBe('/alerts/e1');
    page.unmount();
    render(<MemoryRouter><AlertListPage /></MemoryRouter>);
    expect(await screen.findByText('재발 2번째')).toBeTruthy();
  });

  it('교육은 날짜와 관련 알림을 함께 저장한다', async () => {
    const { sent } = mockApi({ '/events': [{ id: 'e1', title: '비상구 막힘', opened_at: '2026-03-01T15:30:00Z' }] });
    render(<MemoryRouter><TrainingPage /></MemoryRouter>);
    expect(await screen.findByText('2026-03-02 · 비상구 막힘')).toBeTruthy(); // 한국 시간의 날짜
    change(screen.getByLabelText('대상 그룹'), '야간조');
    change(screen.getByLabelText('교육 내용'), '통로 비우기');
    change(screen.getByLabelText('교육한 날'), '2026-03-03');
    change(screen.getByLabelText(/관련 알림/), 'e1');
    fireEvent.click(screen.getByText('등록 (즉시 반영)'));
    await waitFor(() => expect(sent().length).toBe(1));
    expect(sent()[0].body).toEqual({ target_group: '야간조', summary: '통로 비우기', trained_on: '2026-03-03', related_event_id: 'e1', attendees_json: [] });
  });

  it('학습 사진은 새 묶음에 여러 장 올리고 저장하지 못한 이유를 보여 준다', async () => {
    const { sent } = mockApi({ '/custom-datasets/d1/photos': { saved: 1, skipped: [{ name: 'b.jpg', reason: '사진에 사람이 있습니다.' }] }, '/custom-datasets': { id: 'd1', map: null } });
    vi.mocked(fetch).mockImplementationOnce(async () => new Response('[]', { status: 200 })); // 첫 목록은 비어 있다
    render(<DatasetUpload />);
    change(screen.getByLabelText('새 묶음 이름'), '소화기 보강');
    fireEvent.click(screen.getByLabelText(/합성/));
    expect((screen.getByText(/평가용/) as HTMLOptionElement).disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(/합성/));
    fireEvent.change(screen.getByLabelText(/한 번에 20장/), { target: { files: [new File(['a'], 'a.jpg'), new File(['b'], 'b.jpg')] } });
    vi.mocked(fetch).mockClear();
    const original = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (p: any, i: any) => (i?.method ? original(p, i) : new Response('[]', { status: 200 })));
    fireEvent.submit(screen.getByText('사진 올리기').closest('form')!);
    expect(await screen.findByText('b.jpg: 사진에 사람이 있습니다.')).toBeTruthy();
    expect(sent().map((c) => c.path)).toEqual(['/custom-datasets', '/custom-datasets/d1/photos']);
    expect(sent()[1].body.getAll('files').length).toBe(2);
    expect(sent()[1].body.get('is_synthetic')).toBe('false');
  });

  it('결재선은 단계를 고쳐 결재로 올리고, 서버가 거절하면 이유를 보여 준다', async () => {
    const steps = [{ step_type: 'REVIEW', assignee_ref: 'SAFETY_OFFICER', due_hours: 24, escalate_to_ref: null }, { step_type: 'FINAL_APPROVE', assignee_ref: 'FIELD_MANAGER', due_hours: 24, escalate_to_ref: null }];
    const routes: any = { '/approval-templates/t1': {} };
    const { sent } = mockApi(routes);
    const done = vi.fn();
    render(<TemplateEditor template={{ id: 't1', name: '오탐', steps }} onDone={done} onCancel={() => {}} />);
    const send = screen.getByText('변경 결재 올리기') as HTMLButtonElement;
    expect(send.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText('1단계 빼기'));
    change(screen.getByLabelText('1단계 역할'), 'SITE_ADMIN');
    routes['/approval-templates/t1'] = { fail: '맡은 사용자가 없습니다' };
    fireEvent.click(send);
    expect((await screen.findByRole('alert')).textContent).toBe('맡은 사용자가 없습니다');
    routes['/approval-templates/t1'] = {};
    fireEvent.click(send);
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(sent().at(-1)).toMatchObject({ method: 'PUT', body: { steps: [{ step_type: 'FINAL_APPROVE', assignee_ref: 'SITE_ADMIN', due_hours: 24 }] } });
  });

  it('대리 결재는 고른 날의 처음부터 끝까지다', async () => {
    const { sent } = mockApi();
    render(<DelegationForm users={[{ id: 'me', name: '나', is_active: true }, { id: 'u1', name: '동료', is_active: true, roles: [] }]} meId="me" onDone={() => {}} />);
    expect(screen.queryByText(/^나/)).toBeNull();
    change(screen.getByLabelText('대신할 사람'), 'u1');
    change(screen.getByLabelText('문서 종류'), 'FALSE_POSITIVE');
    change(screen.getByLabelText('시작일'), '2099-03-05');
    expect((screen.getByLabelText('마지막 날') as HTMLInputElement).value).toBe('2099-03-05');
    fireEvent.click(screen.getByText('대리 결재 등록'));
    await waitFor(() => expect(sent().length).toBe(1));
    expect(sent()[0].body).toMatchObject({ delegate_user_id: 'u1', doc_type: 'FALSE_POSITIVE', valid_from: '2099-03-05T00:00:00+09:00', valid_to: '2099-03-05T23:59:59+09:00' });
    const d = { is_active: true, valid_from: '2026-03-01T00:00:00Z', valid_to: '2026-03-03T00:00:00Z' };
    expect(['2026-02-01', '2026-03-02', '2026-04-01'].map((t) => delegationState(d, Date.parse(t)))).toEqual(['예정', '적용 중', '끝남']);
  });

  it('알림 정책은 바꾼 값만 초로 올린다', async () => {
    const { sent } = mockApi();
    const done = vi.fn();
    render(<PolicyEditor policy={{ id: 'p1', alert_level: 'PRIORITY', channels_json: ['SSE', 'SLACK'], remind_interval_sec: 300, escalate_after_sec: 900, escalation_target_role: 'FIELD_MANAGER' }} onDone={done} onCancel={() => {}} />);
    expect((screen.getByLabelText('화면') as HTMLInputElement).disabled).toBe(true);
    fireEvent.click(screen.getByText('변경 결재 올리기'));
    expect((await screen.findByRole('alert')).textContent).toBe('바꾼 값이 없습니다.');
    change(screen.getByLabelText(/다시 알리는 간격/), '10');
    fireEvent.click(screen.getByLabelText('메일'));
    fireEvent.click(screen.getByText('변경 결재 올리기'));
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(sent()[0]).toEqual({ path: '/notification-policies/p1', method: 'PATCH', body: { channels_json: ['SSE', 'SLACK', 'SMTP'], remind_interval_sec: 600 } });
  });

  it('감사 기록은 거르고 바뀌기 전과 뒤의 값을 펼친다', async () => {
    const { calls } = mockApi({ '/audit-logs': [{ id: 'l1', actor_name: '관리자', action: 'USER_UPDATED', resource_type: 'USER', created_at: '2026-03-01T00:00:00Z', before_json: { is_active: true }, after_json: { is_active: false } }] });
    const users = [{ id: 'u1', name: '담당 가' }];
    render(<AuditLog users={users} />);
    fireEvent.click(await screen.findByText('값 보기'));
    expect(screen.getByText('true')).toBeTruthy();
    expect(screen.getByText('false')).toBeTruthy();
    change(screen.getByLabelText('한 사람'), 'system');
    change(screen.getByLabelText('기록 시작일'), '2026-03-01');
    await waitFor(() => expect(calls.at(-1)!.path).toBe('/audit-logs?date_from=2026-03-01&actor_id=system'));
  });

  it('파기 담당자는 관리자 가운데서 고르고, 없으면 알려 준다', async () => {
    const { sent } = mockApi({ '/sites': [{ id: 's', disposal_manager_id: null }] });
    const done = vi.fn();
    const users = [{ id: 'a', name: '관리 가', is_active: true, roles: ['SITE_ADMIN'] }, { id: 'b', name: '담당 나', is_active: true, roles: ['VIEWER'] }, { id: 'c', name: '관리 다', is_active: false, roles: ['SITE_ADMIN'] }];
    render(<DisposalManager users={users} onDone={done} />);
    expect(await screen.findByText(/담당자가 없습니다/)).toBeTruthy();
    expect(screen.queryByText('담당 나')).toBeNull();
    expect(screen.queryByText('관리 다')).toBeNull();
    change(screen.getByLabelText('사진 파기 담당자'), 'a');
    await waitFor(() => expect(done).toHaveBeenCalled());
    expect(sent()).toEqual([{ path: '/sites/disposal-manager', method: 'PUT', body: { user_id: 'a' } }]);
    expect(screen.queryByText(/담당자가 없습니다/)).toBeNull();
  });

  it('결재 화면은 결재선과 알림 정책을 말로 보여 준다', async () => {
    mockApi();
    render(<ApprovalDiff req={{ id: 'r', draft_payload_json: {}, diff: { remind_interval_sec: { before: 300, after: 600 }, steps: { before: [], after: [{ step_type: 'FINAL_APPROVE', assignee_ref: 'FIELD_MANAGER', due_hours: 24, escalate_to_ref: null }] } } }} />);
    expect(await screen.findByText('10분')).toBeTruthy();
    expect(screen.getByText('최종 결재(현장 관리자, 24시간, 넘기면 시스템 관리자)')).toBeTruthy();
  });
});
