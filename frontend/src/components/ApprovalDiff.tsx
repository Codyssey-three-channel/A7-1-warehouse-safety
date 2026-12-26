// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { useEffect, useState } from 'react';
import { apiFetch, ROLE_LABELS } from '../lib/api';
import { CHANNELS, className, DAYS, ROLES, RULE_TYPES, STEP_TYPES } from '../lib/labels';
import { AuthImage } from './Common';
import Looks from './Looks';
import PointPicker from './PointPicker';

const LABELS: Record<string, string> = {
  name: '이름', label: '물체 이름', description: '설명', model_class_name: '종류', importance: '중요도', is_priority_safety: '중요 구역', is_active: '사용', is_hazardous: '위험물',
  expected_qty: '최소 수량', max_qty: '최대 수량', safety_margin_cm: '안전 거리(cm)', boundary_tolerance_cm: '경계로 볼 폭(cm)', check_interval_sec: '점검 간격(초)',
  violation_alert_sec: '이탈·걸침 알림까지(초)', sustained_alert_sec: '비거나 부족할 때 알림까지(초)', cooldown_sec: '같은 알림을 다시 낼 때까지(초)', allowed_absence_sec: '비어도 되는 시간(초)',
  check_other_items: '다른 물건 확인', allow_auto_resolve: '자동 종결', assignments: '담당자', schedules: '운영 시간', polygon_json: '구역 모양', rule: '규칙', assignee_user_id: '주 담당자',
  facility_name: '건물', line_name: '라인', channel: '채널', input_type: '입력 방식', ref_asset_id: '기준 사진', camera_id: '카메라', zone_id: '구역',
  channels_json: '알림 채널', remind_interval_sec: '다시 알리는 간격', escalate_after_sec: '상급자에게 알리기까지', escalation_target_role: '상급자', steps: '결재 순서',
  world_width_cm: '바닥 가로(cm)', world_height_cm: '바닥 세로(cm)', image_points_json: '바닥 네 모서리', reprojection_error_cm: '보정 오차(cm)',
};
const PHOTOS = ['ref_asset_id', 'ref_extra_ids_json']; // 표 아래에 사진으로 보여 준다
const HIDDEN = ['looks_json', 'geometry_json', 'seg_mask_json', 'registration_mode'];

/** 결재할 사람이 무엇이 바뀌는지 알아볼 수 있게 보여 준다. */
export default function ApprovalDiff({ req }: { req: any }) {
  const [names, setNames] = useState<Record<string, string>>({});
  const [photo, setPhoto] = useState<string | null>(null);
  const draft = req.draft_payload_json || {};
  const diff: Record<string, { before: any; after: any }> = Object.keys(req.diff || {}).length ? req.diff : Object.fromEntries(Object.entries(draft).map(([k, v]) => [k, { before: null, after: v }]));
  const shape = draft.polygon_json || draft.image_points_json;

  useEffect(() => {
    let active = true;
    setPhoto(null);
    Promise.all([apiFetch<any[]>('/users'), apiFetch<any[]>('/cameras'), apiFetch<any[]>('/zones')]).then(([users, cams, zones]) => {
      if (!active) return;
      setNames(Object.fromEntries([...users, ...cams, ...zones].map((x) => [x.id, x.name])));
      const camId = draft.camera_id || zones.find((z) => z.id === req.target_id)?.camera_id || req.target_id;
      setPhoto(cams.find((c) => c.id === camId)?.photo_asset_id || null);
    }).catch(() => {});
    return () => { active = false; };
  }, [req.id]);

  function show(key: string, v: any): string {
    if (v === null || v === undefined || v === '') return '없음';
    if (typeof v === 'boolean') return v ? '예' : '아니요';
    if (key === 'channels_json') return v.map((c: string) => CHANNELS[c] || c).join(', ');
    if (key === 'remind_interval_sec' || key === 'escalate_after_sec') return `${v / 60}분`;
    if (key === 'escalation_target_role') return ROLE_LABELS[v] || v;
    if (key === 'steps') return v.map((s: any) => `${STEP_TYPES[s.step_type]}(${ROLE_LABELS[s.assignee_ref]}${s.step_type === 'CC' ? '' : `, ${s.due_hours}시간, 넘기면 ${ROLE_LABELS[s.escalate_to_ref || 'SITE_ADMIN']}`})`).join(' → ');
    if (key === 'importance') return v === 'HIGH' ? '중요' : '일반';
    if (key === 'model_class_name') return className(v);
    if (key === 'polygon_json' || key === 'image_points_json') return `점 ${v.length}개`;
    if (key === 'assignments') return v.map((a: any) => `${names[a.user_id] || '알 수 없음'}(${ROLES[a.role as keyof typeof ROLES]})`).join(', ') || '없음';
    if (key === 'schedules') return v.map((s: any) => `${DAYS[s.day_of_week]} ${s.start_time}~${s.end_time}`).join(', ') || '하루 종일';
    if (key === 'rule') return `${RULE_TYPES[v.rule_type]}, ${v.target_classes_json.map(className).join(', ')}, 안전 거리 ${v.safety_margin_cm}cm`;
    if (key === 'target_classes_json') return v.map(className).join(', ');
    if (names[v]) return names[v];
    return typeof v === 'object' ? JSON.stringify(v) : String(v);
  }

  return (
    <div className="space-y-2">
      <table className="w-full text-left">
        <thead className="bg-slate-50"><tr><th className="px-2 py-1">항목</th><th className="px-2 py-1">변경 전</th><th className="px-2 py-1">변경 후</th></tr></thead>
        <tbody className="divide-y divide-slate-100">
          {Object.entries(diff).filter(([k, d]) => !HIDDEN.includes(k) && !PHOTOS.includes(k) && !(d.before === null && d.after === null)).map(([k, d]) => (
            <tr key={k} className="align-top"><td className="px-2 py-1 font-medium">{LABELS[k] || k}</td><td className="px-2 py-1 break-all text-slate-600">{show(k, d.before)}</td><td className="px-2 py-1 break-all font-semibold">{show(k, d.after)}</td></tr>
          ))}
        </tbody>
      </table>
      {diff.ref_asset_id && (
        <div className="grid grid-cols-2 gap-2">
          <div>변경 전{diff.ref_asset_id.before ? <AuthImage assetId={diff.ref_asset_id.before} alt="지금 기준 사진" /> : <p>없음</p>}</div>
          <div>변경 후<AuthImage assetId={diff.ref_asset_id.after} alt="새 기준 사진" /></div>
        </div>
      )}
      {diff.ref_extra_ids_json && (
        <div>
          <p>빛이 다를 때의 기준 사진</p>
          {diff.ref_extra_ids_json.after?.length > 0
            ? <Looks ids={diff.ref_extra_ids_json.after} label={(id) => (diff.ref_extra_ids_json.before?.includes(id) ? '지금 쓰는 사진' : '새로 더하는 사진')} />
            : <p>모두 뺍니다.</p>}
        </div>
      )}
      {diff.looks_json?.after && (
        <div>
          <p>등록한 모습 (이 면이 보이면 모델이 배우지 않은 물건도 찾습니다)</p>
          <Looks ids={diff.looks_json.after} label={(id) => (diff.looks_json.before?.includes(id) ? '지금 쓰는 모습' : '새로 더하는 모습')} />
          {(diff.looks_json.before || []).some((id: string) => !diff.looks_json.after.includes(id)) && <><p>지우는 모습</p><Looks ids={diff.looks_json.before.filter((id: string) => !diff.looks_json.after.includes(id))} label={() => '지우는 모습'} /></>}
        </div>
      )}
      {shape && photo && <PointPicker assetId={photo} alt="새로 정한 위치" points={shape} />}
    </div>
  );
}
