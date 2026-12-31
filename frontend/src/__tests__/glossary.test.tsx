import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { AssistantPage } from '../pages/ReportsTrainingLlm';

const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }));
vi.mock('../lib/api', async (original) => ({ ...(await original<object>()), apiFetch }));

describe('용어 사전', () => {
  let meaning = '';
  beforeEach(() => {
    meaning = '';
    apiFetch.mockImplementation(async (path: string, init?: RequestInit) => {
      const body = init?.body ? JSON.parse(String(init.body)) : null;
      if (path === '/llm/glossary' && init?.method === 'POST') { meaning = body.meaning; return {}; }
      if (path === '/llm/glossary') return { terms: meaning ? [{ id: '1', term: '뒷문', meaning }] : [], gaps: [] };
      if (path === '/llm/query') {
        return meaning || body.skip_unknown
          ? { valid: true, rows: [], unknown_terms: meaning ? [] : ['뒷문'], used_terms: meaning ? ['뒷문'] : [], applied_plan: { summary_ko: '뒷문 알림' } }
          : { valid: false, error: '사전에 없는 말이 있어 조회하지 않았습니다: 뒷문', rows: [], unknown_terms: ['뒷문'], used_terms: [], applied_plan: null };
      }
      return {};
    });
    render(<MemoryRouter><AssistantPage /></MemoryRouter>);
    fireEvent.click(screen.getByText('실행'));
  });

  it('모르는 말의 뜻을 추가하면 같은 질문을 다시 한다', async () => {
    fireEvent.change(await screen.findByLabelText('뒷문의 뜻'), { target: { value: '북쪽 비상구' } });
    fireEvent.click(screen.getByText('사전에 추가하고 다시 조회'));
    expect(await screen.findByText('사전에서 찾은 말: 뒷문')).toBeTruthy();
    expect(await screen.findByText('북쪽 비상구')).toBeTruthy();
  });

  it('그 말을 빼고 조회하면 뺐다고 알려 준다', async () => {
    fireEvent.click(await screen.findByText('이 말을 빼고 조회'));
    await waitFor(() => expect(screen.getByText('뜻을 몰라 빼고 조회한 말: 뒷문')).toBeTruthy());
  });
});

it('점검 기록이 나오면 물건의 수가 아니라고 알려 준다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: true, rows: [{ id: '1' }, { id: '2' }], unknown_terms: [], used_terms: [], applied_plan: { table: 'inspections', summary_ko: 'CAM-02 소화기 부재' } }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText('점검 기록 2건을 보여 줍니다. 점검할 때마다 한 건씩 쌓이므로 물건의 수가 아닙니다.')).toBeTruthy();
});

it('목록보다 많은 알림은 전체 건수와 많은 곳을 함께 보여 준다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: true, rows: [{ id: '1' }, { id: '2' }], unknown_terms: [], used_terms: [], applied_plan: { table: 'events', summary_ko: '알림' }, totals: { count: 12, zones: [{ name: '비상구', count: 9 }, { name: '통로', count: 3 }], objects: [{ name: '말통', count: 5 }] } }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText('알림 모두 12건 가운데 최근 2건을 보여 줍니다.')).toBeTruthy();
  expect(screen.getByText('많이 난 구역: 비상구 9건, 통로 3건')).toBeTruthy();
  expect(screen.getByText('많이 나온 물건: 말통 5건')).toBeTruthy();
});

it.each([
  ['objects', { count: 14, zones: [{ name: '비상구', count: 9 }], objects: [{ name: '말통', count: 7 }, { name: '소화기', count: 7 }, { name: '손수레', count: 1 }] }, '알림이 가장 많이 난 물건: 1위 말통 7건, 1위 소화기 7건, 3위 손수레 1건', '많이 난 구역: 비상구 9건'],
  ['zones', { count: 1, zones: [{ name: '비상구', count: 1 }], objects: [] }, '알림이 가장 많이 난 구역: 1위 비상구 1건', null],
  ['objects', { count: 2, zones: [{ name: '비상구', count: 2 }], objects: [] }, '물건 이름이 적힌 알림이 없어 순위를 셀 수 없습니다.', '많이 난 구역: 비상구 2건'],
])('순위를 물으면 그 답을 먼저 보여 준다 (%s)', async (rank_by, totals, first, second) => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: true, rows: [{ id: '1' }], unknown_terms: [], used_terms: [], applied_plan: { table: 'events', summary_ko: '알림', rank_by }, totals }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  const answer = await screen.findByText(first);
  expect(answer.compareDocumentPosition(document.querySelector('pre')!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  if (second) expect(answer.compareDocumentPosition(screen.getByText(second)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

it('무엇을 찾을지 모르는 질문은 막은 것처럼 보이지 않는다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: false, unclear: true, error: '무엇을 찾을지 알아듣지 못했습니다.', rows: [], unknown_terms: [], applied_plan: null }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText('질문을 알아듣지 못함')).toBeTruthy();
  expect(screen.queryByText('보안 정책 차단')).toBeNull();
});

it('바꿔 달라는 말에는 조회만 할 수 있다고 알린다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: false, read_only: true, error: '아무것도 바꾸지 않았습니다.', rows: [], unknown_terms: [], applied_plan: null }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText('조회만 할 수 있음')).toBeTruthy();
  expect(screen.queryByText('보안 정책 차단')).toBeNull();
});

it('찾은 것이 없으면 빈 화면으로 두지 않는다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: true, rows: [], unknown_terms: [], used_terms: [], applied_plan: { table: 'events', summary_ko: '알림' }, totals: { count: 0, zones: [], objects: [] } }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText(/찾은 것이 없습니다/)).toBeTruthy();
});

it('급한 순으로 고른 목록은 최근이라고 하지 않는다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: true, rows: [{ id: '1' }, { id: '2' }], unknown_terms: [], used_terms: [], applied_plan: { table: 'events', order: 'urgent', summary_ko: '알림' }, totals: { count: 12, zones: [], objects: [] } }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText('알림 모두 12건 가운데 급한 것부터 2건을 보여 줍니다.')).toBeTruthy();
});

it('기간 밖에 남은 알림이 있으면 찾은 것이 없다고 하지 않는다', async () => {
  apiFetch.mockImplementation(async (path: string) => path === '/llm/query'
    ? { valid: true, rows: [], open_outside_period: 3, unknown_terms: [], used_terms: [], applied_plan: { table: 'events', summary_ko: '알림' }, totals: { count: 0, zones: [], objects: [] } }
    : { terms: [], gaps: [] });
  render(<MemoryRouter><AssistantPage /></MemoryRouter>);
  fireEvent.click(screen.getByText('실행'));
  expect(await screen.findByText('이 기간 밖에 처리가 끝나지 않은 알림이 3건 있습니다.')).toBeTruthy();
  expect(screen.queryByText(/찾은 것이 없습니다/)).toBeNull();
});
