/**
 * 프론트엔드 TDD 전용 Mock API 라우터 및 결정론적 픽스처 데이터.
 */

export const MOCK_DEMO_MODE = {
  mode: 'demo',
  demo_features_enabled: true,
  detector_backend: 'mock',
  segmenter_backend: 'mock',
  llm_backend: 'mock',
  storage_backend: 'local',
  is_mock_ai: true,
};

export const MOCK_PROD_MODE = {
  mode: 'production',
  demo_features_enabled: false,
  detector_backend: 'yolov8',
  segmenter_backend: 'mobilesam',
  llm_backend: 'ollama',
  storage_backend: 'minio',
  is_mock_ai: false,
};

export const MOCK_FACILITIES = [
  {
    id: 'fac-1',
    name: '본관 1층 연구소·창고동',
    is_active: true,
    lines: [
      {
        id: 'line-1',
        name: '라인 A — 출입·보관 구역',
        is_active: true,
        zones: [
          {
            id: 'zone-exit',
            name: '비상구-통로-01',
            camera_id: 'cam-1',
            camera_name: 'CAM-01 비상구·자재 구역',
            is_priority_safety: true,
            is_active: true,
            version: 1,
          },
          {
            id: 'zone-5s',
            name: '자재정위치-04',
            camera_id: 'cam-1',
            camera_name: 'CAM-01 비상구·자재 구역',
            is_priority_safety: false,
            is_active: true,
            version: 1,
          },
        ],
      },
    ],
  },
];

export const MOCK_CAMERAS = [
  { id: 'cam-1', name: 'CAM-01 비상구·자재 구역', health: { status: 'ONLINE', error_detail: null } },
  { id: 'cam-2', name: 'CAM-02 말통·소화기 구역', health: { status: 'OFFLINE', error_detail: 'MOCK_RTSP_DISCONNECTED' } },
];

export const MOCK_EVENTS = [
  {
    id: 'ev-1',
    zone_id: 'zone-exit',
    zone_name: '비상구-통로-01',
    title: '비상구-통로-01 금지 구역 침범/적치',
    alert_level: 'PRIORITY',
    inspection_verdict: 'VIOLATION_CANDIDATE',
    action_status: 'ALERT_OPEN',
    occurrence_count: 2,
    opened_at: '2026-12-20T01:00:00Z',
    last_seen_at: '2026-12-20T01:05:00Z',
  },
];

export const MOCK_APPROVAL_INBOX = [{ id: 'appr-1', title: '안전 마진 상향', status: 'PENDING' }];

export const MOCK_REPORT_SUMMARY = {
  period_start: '2026-12-14',
  period_end: '2026-12-20',
  data_type: 'INTERNAL_5S',
  total_inspections: 10,
  normal_count: 6,
  unavailable_count: 2,
  boundary_count: 1,
  normal_rate_pct: 85.71,
  total_events: 2,
  provisional_alerts: 1,
  confirmed_violations: 0,
  boundary_events_excluded_from_violations: 1,
  closed_events: 1,
  closure_rate_pct: 50.0,
  avg_ack_minutes: 3.5,
  avg_resolve_minutes: 12.0,
  daily_trend: [{ date: '2026-12-20', count: 2 }],
  saved_reports: [],
  disclaimer: '본 보고서의 자동 스냅샷 점검 결과는 법정 안전 점검 및 사람의 현장 확인을 대체하지 않습니다.',
};

export function createMockFetch(routes: Record<string, { status?: number; body: unknown }>) {
  return async (input: RequestInfo | URL): Promise<Response> => {
    const url = typeof input === 'string' ? input : input.toString();
    const matchedKey = Object.keys(routes).find((k) => url === k || url.startsWith(k + '?') || url.endsWith(k));
    if (!matchedKey) {
      return new Response(JSON.stringify({ detail: `unmocked path: ${url}` }), { status: 404 });
    }
    const spec = routes[matchedKey];
    return new Response(JSON.stringify(spec.body), {
      status: spec.status ?? 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };
}
