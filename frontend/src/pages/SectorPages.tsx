// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/pages/SectorPages.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { ChangeEvent, FormEvent, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { apiFetch, formatKST, getSavedUser } from '../lib/api';
import { useLiveReload } from '../lib/live';
import { className, DAYS, OBJECT_CLASSES, PLANNED, ROLES, RULE_TYPES, VERDICTS } from '../lib/labels';
import { AuthImage } from '../components/Common';
import DatasetUpload from '../components/DatasetUpload';
import Looks from '../components/Looks';
import VideoCheck from '../components/VideoCheck';
import PointPicker, { addPoint, Point } from '../components/PointPicker';
import { AssignmentEditor, CameraCreateForm, ObjectEditor, RuleEditor, ScheduleEditor, useObjectFields, ZoneEditor } from './ZoneEditors';

export function SectorDetailPage() {
  const { zoneId } = useParams();
  const navigate = useNavigate();
  const [zones, setZones] = useState<any[]>([]);
  const [detail, setDetail] = useState<any | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [memoDraft, setMemoDraft] = useState<Record<string, string>>({});
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    const zs = await apiFetch<any[]>('/zones');
    setZones(zs);
    const tid = zoneId && zoneId !== 'default' ? zoneId : zs[0]?.id;
    if (tid) {
      const d = await apiFetch(`/zones/${tid}`);
      setDetail(d);
    }
  }

  useEffect(() => {
    load();
  }, [zoneId]);
  useLiveReload(() => load().catch(() => {}), (u) => u.type === 'inspection.completed' && u.data?.camera_id === detail?.zone.camera_id);

  async function saveMemo(objId: string) {
    try {
      await apiFetch(`/objects/${objId}/memo`, {
        method: 'PATCH',
        body: JSON.stringify({ memo: memoDraft[objId] || '' }),
      });
      setMsg('메모를 저장했습니다.');
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  function onDone(m: string) {
    setMsg(m);
    if (!m.startsWith('오류')) {
      setEditing(null);
      load();
    }
  }

  const toggle = (key: string) => (
    <button onClick={() => setEditing(editing === key ? null : key)} className="rounded border border-slate-300 px-2 py-0.5 text-[11px] font-medium hover:bg-slate-50">
      {editing === key ? '닫기' : '바꾸기'}
    </button>
  );
  const roles = getSavedUser()?.roles || [];
  const manager = roles.some((r) => ['SITE_ADMIN', 'FIELD_MANAGER', 'SAFETY_OFFICER'].includes(r));
  const canEdit = manager || roles.includes('ZONE_ASSIGNEE');
  const objects = (detail?.objects || []).filter((o: any) => o.is_active);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h1 className="text-xl font-bold text-slate-900">섹터 상세</h1>
          <select
            value={detail?.zone?.id || ''}
            onChange={(e) => navigate(`/sectors/${e.target.value}`)}
            className="rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium"
          >
            {zones.map((z) => (
              <option key={z.id} value={z.id}>{z.name}</option>
            ))}
          </select>
        </div>
        {detail && (
          <div className="flex gap-2">
            {manager && <Link to="/zones/new" className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700">구역 등록</Link>}
            <Link to={`/zones/${detail.zone.id}/register`} className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700">
              물체 등록
            </Link>
            <Link to={`/cameras/${detail.camera?.id}/calibration`} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              바닥 거리 보정
            </Link>
          </div>
        )}
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      {detail?.pending_approvals?.length > 0 && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900 flex items-center justify-between">
          <span>
            <strong>결재 대기 중인 변경 초안 {detail.pending_approvals.length}건:</strong>{' '}
            {detail.pending_approvals.map((p: any) => p.title).join(', ')} (승인 전 운영본 유지)
          </span>
          <Link to="/approvals" className="font-bold underline">결재함 이동</Link>
        </div>
      )}

      {detail && (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-3">
            <div className="flex items-center justify-between">
              <div className="text-sm font-bold text-slate-800">
                {detail.zone.name} <span className="text-xs font-normal text-slate-500">v{detail.zone.version}</span>
              </div>
              <div className="flex gap-1.5 text-[11px]">
                {detail.calibration.mode === 'HOMOGRAPHY' ? (
                  <span className="rounded bg-emerald-100 text-emerald-800 px-2 py-0.5 font-semibold">
                    바닥 거리 보정됨 (오차 {detail.calibration.reprojection_error_cm}cm)
                  </span>
                ) : (
                  <span className="rounded bg-red-100 text-red-800 px-2 py-0.5 font-semibold">바닥 거리 보정 안 됨</span>
                )}
              </div>
            </div>
            <AuthImage assetId={detail.latest_overlay_asset_id} alt={detail.zone.name} />
            <p className="text-xs text-slate-600">{detail.zone.description}</p>
            {canEdit && <ZoneEditor key={`${detail.zone.id}-${detail.zone.version}`} detail={detail} onDone={onDone} />}
          </div>

          <div className="space-y-3">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-800 mb-2">구역 규칙</h2>
              {detail.rules.map((r: any) => (
                <div key={r.id} className="rounded-lg border border-slate-200 p-3 text-xs space-y-1 mb-2">
                  <div className="flex justify-between font-bold">
                    <span>{r.name}</span>
                    <span className="text-slate-500">v{r.version}</span>
                  </div>
                  <div className="text-slate-600">{RULE_TYPES[r.rule_type]} · {(r.target_classes_json || []).map(className).join(', ')}</div>
                  <div className="text-slate-600">안전 거리 {r.safety_margin_cm}cm · 경계 폭 {r.boundary_tolerance_cm}cm · 이탈 알림 {r.violation_alert_sec}초 · 비거나 부족 알림 {r.sustained_alert_sec}초</div>
                  <div className="text-slate-600">자동종결: {r.allow_auto_resolve ? '주의만 허용' : '불가(결재 필수)'}{r.check_other_items ? ' · 다른 물건 확인' : ''}</div>
                  {r.unknown_classes?.length > 0 && <div className="font-semibold text-red-700">지금 모델은 {r.unknown_classes.join(', ')}을(를) 찾지 못합니다. 이 규칙은 점검 불가로 기록됩니다.</div>}
                  {manager && toggle(r.id)}
                  {editing === r.id && <RuleEditor detail={detail} rule={r} onDone={onDone} />}
                </div>
              ))}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex items-center justify-between mb-2"><h2 className="text-sm font-bold text-slate-800">담당자</h2>{manager && toggle('assign')}</div>
              <div className="space-y-1 text-xs mb-3">
                {detail.assignments.length === 0 && <div className="font-semibold text-red-700">담당자가 없어 메일 알림이 가지 않습니다.</div>}
                {detail.assignments.map((a: any) => (
                  <div key={a.user_id} className="flex justify-between"><span>{a.user_name}</span><span className="text-slate-600">{ROLES[a.role as keyof typeof ROLES]}</span></div>
                ))}
                {editing === 'assign' && <AssignmentEditor zoneId={detail.zone.id} assignments={detail.assignments} onDone={onDone} />}
              </div>
              <div className="flex items-center justify-between mb-2"><h2 className="text-sm font-bold text-slate-800">운영 시간</h2>{manager && !detail.zone.is_priority_safety && toggle('schedule')}</div>
              <div className="space-y-0.5 text-xs text-slate-600">
                {detail.zone.is_priority_safety || detail.schedules.length === 0
                  ? '하루 종일 알립니다.'
                  : detail.schedules.filter((x: any) => x.mode === 'ALERT_ON').map((x: any) => <div key={`${x.day_of_week}-${x.start_time}`}>{DAYS[x.day_of_week]} {x.start_time}~{x.end_time}</div>)}
                {editing === 'schedule' && <ScheduleEditor zoneId={detail.zone.id} schedules={detail.schedules} onDone={onDone} />}
              </div>
            </div>

            <PlannedUseCard key={detail.zone.id} zoneId={detail.zone.id} important={detail.zone.is_priority_safety || objects.some((o: any) => o.importance === 'HIGH')} onMessage={setMsg} />

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-800 mb-2">등록한 물체</h2>
              {objects.length === 0 ? (
                <div className="text-xs text-slate-400">등록한 물체가 없습니다.</div>
              ) : (
                objects.map((o: any) => (
                  <div key={o.id} className="border-t border-slate-100 pt-2 mt-2 first:border-0 first:pt-0 first:mt-0 text-xs space-y-1">
                    <div className="flex items-center justify-between"><span className="font-bold">{o.label}{o.importance === 'HIGH' && <span className="ml-1 rounded bg-red-100 px-1.5 text-red-800">중요</span>}</span>{canEdit && toggle(o.id)}</div>
                    <div className="text-slate-600">{className(o.model_class_name)} · 최소 {o.expected_qty ?? '-'} · 최대 {o.max_qty ?? '-'}{o.safety_margin_cm !== null ? ` · 안전 거리 ${o.safety_margin_cm}cm` : ''}{o.is_hazardous ? ' · 위험물' : ''}{o.looks_json?.length ? ` · 등록한 모습 ${o.looks_json.length}개` : ''}</div>
                    {editing === o.id && <ObjectEditor object={o} detail={detail} onDone={onDone} />}
                    <div className="flex gap-1.5">
                      <input
                        className="flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
                        placeholder="메모"
                        value={memoDraft[o.id] ?? o.memo}
                        onChange={(e) => setMemoDraft({ ...memoDraft, [o.id]: e.target.value })}
                      />
                      <button onClick={() => saveMemo(o.id)} className="rounded bg-sky-600 px-2 py-1 text-xs text-white">저장</button>
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function PlannedUseCard({ zoneId, important, onMessage }: { zoneId: string; important: boolean; onMessage: (m: string) => void }) {
  const [uses, setUses] = useState<any[]>([]);
  const [form, setForm] = useState({ kind: important ? 'UNDER_REPAIR' : 'IN_USE', target: '', substitute: '', starts_at: '', ends_at: '' });

  async function load() {
    setUses(await apiFetch<any[]>(`/zones/${zoneId}/planned-uses`));
  }

  useEffect(() => {
    load();
  }, [zoneId]);

  async function add(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await apiFetch<any>(`/zones/${zoneId}/planned-uses`, {
        method: 'POST',
        body: JSON.stringify({ kind: form.kind, target: form.target, substitute: form.substitute, starts_at: new Date(form.starts_at).toISOString(), ends_at: new Date(form.ends_at).toISOString() }),
      });
      setForm({ kind: important ? 'UNDER_REPAIR' : 'IN_USE', target: '', substitute: '', starts_at: '', ends_at: '' });
      if (r.message) onMessage(r.message);
      load();
    } catch (err: any) {
      onMessage(`오류: ${err.message}`);
    }
  }

  async function cancel(id: string) {
    try {
      await apiFetch(`/zones/${zoneId}/planned-uses/${id}`, { method: 'DELETE' });
      load();
    } catch (err: any) {
      onMessage(`오류: ${err.message}`);
    }
  }

  const needsApproval = important && form.kind === 'UNDER_REPAIR';
  const input = 'w-full rounded border border-slate-300 px-2 py-1 mt-0.5';
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm text-xs space-y-2">
      <h2 className="text-sm font-bold text-slate-800">사용 중 · 고장 수리 중 미리 입력</h2>
      <p className="text-slate-500">{important ? '중요 구역과 중요한 물건이 있는 구역은 고장 수리 중만 입력할 수 있고 결재를 받아야 합니다. 승인되면 물건이 없다는 알림만 멈추고 다른 알림은 계속합니다.' : '이 시간에는 알리지 않고 점검 기록만 남깁니다. 며칠 걸리면 고장 수리 중으로 입력하세요.'}</p>
      {uses.map((u) => (
        <div key={u.id} className="flex items-center justify-between border-t border-slate-100 pt-1.5">
          <span><strong>{PLANNED[u.kind]}</strong> · {u.target}{u.substitute && ` (대신 ${u.substitute})`} · {formatKST(u.starts_at)} ~ {formatKST(u.ends_at)}</span>
          <button onClick={() => cancel(u.id)} className="ml-2 shrink-0 text-red-600 hover:underline">취소</button>
        </div>
      ))}
      <form onSubmit={add} className="space-y-1.5">
        <label className="block">상태<select className={input} value={form.kind} onChange={(e) => setForm({ ...form, kind: e.target.value })}>{Object.entries(PLANNED).filter(([k]) => !important || k === 'UNDER_REPAIR').map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
        <label className="block">대상<input required className={input} value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} placeholder="예: 대차 2대" /></label>
        {needsApproval && <label className="block">대신 둔 물건<input required className={input} value={form.substitute} onChange={(e) => setForm({ ...form, substitute: e.target.value })} placeholder="예: 예비 소화기 1대" /></label>}
        <label className="block">시작<input required type="datetime-local" className={input} value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} /></label>
        <label className="block">종료<input required type="datetime-local" className={input} value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></label>
        <button className="w-full rounded bg-slate-800 py-1.5 font-semibold text-white">{needsApproval ? '결재 상신' : '입력'}</button>
      </form>
    </div>
  );
}

export function CalibrationPage() {
  const { cameraId } = useParams();
  const navigate = useNavigate();
  const [cams, setCams] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [pts, setPts] = useState<Point[]>([]);
  const [wCm, setWCm] = useState(200);
  const [hCm, setHCm] = useState(300);
  const [previewErr, setPreviewErr] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    const cs = await apiFetch<any[]>('/cameras');
    setCams(cs);
    const cur = cs.find((c) => c.id === cameraId) || cs[0];
    setSelected(cur || null);
    setPts(cur?.calibration?.image_points_json || []);
    setPreviewErr(null);
    if (cur?.calibration?.world_size_cm_json) {
      setWCm(cur.calibration.world_size_cm_json.width_cm || 200);
      setHCm(cur.calibration.world_size_cm_json.height_cm || 300);
    }
  }

  useEffect(() => {
    load();
  }, [cameraId]);

  async function requestReference(otherLight = false) {
    try {
      await apiFetch(`/cameras/${selected.id}/reference-photo${otherLight ? '?other_light=true' : ''}`, { method: 'POST' });
      setMsg('기준 사진 결재를 올렸습니다. 승인되면 반영됩니다.');
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  async function previewOrSubmit(previewOnly: boolean) {
    if (!selected || pts.length !== 4) {
      setMsg('점 4개를 찍으세요.');
      return;
    }
    try {
      const r = await apiFetch(`/cameras/${selected.id}/calibration`, {
        method: 'PUT',
        body: JSON.stringify({ image_points_json: pts, world_width_cm: wCm, world_height_cm: hCm, preview_only: previewOnly }),
      });
      setPreviewErr(r.reprojection_error_cm);
      setMsg(
        previewOnly
          ? `재투영 오차 미리보기: ${r.reprojection_error_cm} cm`
          : `바닥 거리 보정 결재를 올렸습니다. 승인되면 반영됩니다.`,
      );
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  async function handleUpload(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file || !selected) return;
    const fd = new FormData();
    fd.append('camera_id', selected.id);
    fd.append('file', file);
    try {
      const r = await apiFetch('/inspections/upload', { method: 'POST', body: fd });
      await load();
      setMsg(`사진을 점검했습니다. 판정: ${VERDICTS[r.verdict] || r.verdict}`);
    } catch (err: any) {
      setMsg(`업로드 오류: ${err.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-slate-900">카메라 · 바닥 거리 보정</h1>
        <select
          value={selected?.id || ''}
          onChange={(e) => navigate(`/cameras/${e.target.value}/calibration`)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
        >
          {cams.map((c) => (
            <option key={c.id} value={c.id}>{c.name} ({c.health?.status})</option>
          ))}
        </select>
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      {selected?.moved_since && (
        <div className="rounded-xl border border-amber-300 bg-amber-50 px-4 py-2.5 text-xs text-amber-900">
          <strong>카메라가 움직인 것 같습니다</strong> ({formatKST(selected.moved_since)}부터). 화면이 기준 사진과 달라 구역 판정이 틀릴 수 있습니다. 카메라를 원래대로 돌리거나, 바닥 거리 보정과 구역의 점, 기준 사진을 다시 정하세요.
        </div>
      )}

      {selected && (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs text-slate-500 mb-2">길이를 아는 바닥 사각형의 네 모서리를 왼쪽 위, 오른쪽 위, 오른쪽 아래, 왼쪽 아래 순서로 누르세요.</div>
            <PointPicker assetId={selected.photo_asset_id} alt={selected.name} points={pts} onPoint={(p) => setPts(addPoint(pts, p))} />
          </div>

          <div className="space-y-3">
            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2 text-xs">
              <h2 className="text-sm font-bold text-slate-800">실측 크기 입력 (cm)</h2>
              <div className="grid grid-cols-2 gap-2">
                <label>가로(cm)<input type="number" className="w-full rounded border border-slate-300 px-2 py-1 mt-0.5" value={wCm} onChange={(e) => setWCm(Number(e.target.value))} /></label>
                <label>세로(cm)<input type="number" className="w-full rounded border border-slate-300 px-2 py-1 mt-0.5" value={hCm} onChange={(e) => setHCm(Number(e.target.value))} /></label>
              </div>
              <div className="text-[11px] text-slate-500">선택 점: {pts.length}/4 {previewErr !== null ? `· 오차 ${previewErr}cm` : ''}</div>
              <div className="flex gap-2 pt-1">
                <button onClick={() => previewOrSubmit(true)} className="flex-1 rounded bg-slate-700 py-1.5 font-semibold text-white">오차 미리보기</button>
                <button onClick={() => previewOrSubmit(false)} className="flex-1 rounded bg-sky-600 py-1.5 font-semibold text-white">결재 상신</button>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2 text-xs">
              <h2 className="text-sm font-bold text-slate-800">사진이나 영상을 올려 점검</h2>
              <label className="block">사진 한 장 (최대 20MB)<input type="file" accept="image/*" onChange={handleUpload} className="mt-0.5 block w-full text-xs" /></label>
              <VideoCheck key={selected.id} cameraId={selected.id} onDone={load} />
              <div className="text-[11px] text-slate-500">
                상태: {selected.health?.status} · 마지막 성공: {formatKST(selected.health?.last_success_at)}
              </div>
              <div className="text-[11px] text-slate-500">카메라 ID (촬영 장비의 CAMERA_ID에 적는 값): <code className="select-all break-all">{selected.id}</code></div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2 text-xs">
              <h2 className="text-sm font-bold text-slate-800">기준 사진</h2>
              {selected.ref_asset_id ? <AuthImage assetId={selected.ref_asset_id} alt="지금 쓰는 기준 사진" /> : <p className="text-slate-600">아직 없습니다.</p>}
              <p className="text-slate-600">사람과 치워야 할 물건이 없을 때 찍은 사진을 씁니다. 카메라를 옮기거나 조명, 바닥이 바뀌면 다시 정하세요.</p>
              <button onClick={() => requestReference()} className="w-full rounded bg-sky-600 py-1.5 font-semibold text-white">최근 점검 사진으로 바꾸는 결재 올리기</button>
              {selected.ref_asset_id && (
                <>
                  <h3 className="pt-1 font-bold text-slate-800">빛이 다를 때의 기준 사진</h3>
                  {selected.ref_extra_ids.length > 0 && <Looks ids={selected.ref_extra_ids} label={(_, i) => `더한 사진 ${i + 1}`} />}
                  <p className="text-slate-600">밤이나 역광일 때의 빈 바닥 사진을 더해 두면 점검 사진과 밝기가 가장 비슷한 것과 비교합니다. 위의 기준 사진을 바꾸면 여기 사진은 모두 빠집니다.</p>
                  <button onClick={() => requestReference(true)} className="w-full rounded border border-sky-600 py-1.5 font-semibold text-sky-700">최근 점검 사진을 더하는 결재 올리기</button>
                </>
              )}
            </div>
          </div>
        </div>
      )}
      <div className="max-w-md"><CameraCreateForm onDone={setMsg} /></div>
    </div>
  );
}

const NEW_KIND = '__new__'; // 모델이 배우지 않은 물건

export function RegisterObjectPage() {
  const { zoneId } = useParams();
  const [zone, setZone] = useState<any | null>(null);
  const [mode, setMode] = useState<'manual' | 'segment' | 'dataset'>('segment');
  const [segPoly, setSegPoly] = useState<number[][] | null>(null);
  const [label, setLabel] = useState('');
  const [clsName, setClsName] = useState('cardboard_box');
  const [target, setTarget] = useState(''); // 비우면 새 물체, 아니면 이미 등록한 물체에 다른 면을 더한다
  const { values, fields } = useObjectFields(undefined, zone);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<any[]>('/zones').then((zs) => {
      const tid = zoneId && zoneId !== 'default' ? zoneId : zs[0]?.id;
      if (tid) apiFetch(`/zones/${tid}`).then(setZone);
    });
  }, [zoneId]);

  const registered = (zone?.objects || []).filter((o: any) => o.is_active);
  const adding = mode === 'segment' && registered.some((o: any) => o.id === target);

  async function onClickSegment([x, y]: Point) {
    if (mode !== 'segment' || !zone?.latest_raw_asset_id) return;
    setMsg('윤곽을 찾는 중입니다.');
    try {
      const r = await apiFetch('/objects/segment-preview', {
        method: 'POST',
        body: JSON.stringify({ asset_id: zone.latest_raw_asset_id, point_x: x, point_y: y }),
      });
      setSegPoly(r.polygon);
      setMsg(r.prompt_ko);
    } catch (err: any) {
      setSegPoly(null);
      setMsg(`오류: ${err.message}`);
    }
  }

  async function submitObject(e: FormEvent) {
    e.preventDefault();
    if (!zone) return;
    try {
      const look = segPoly ? { photo_asset_id: zone.latest_raw_asset_id } : {};
      const r = adding
        ? await apiFetch(`/objects/${target}`, { method: 'PATCH', body: JSON.stringify({ ...look, look_polygon: segPoly, reason: '다른 면의 모습 더하기' }) })
        : await apiFetch(`/zones/${zone.zone.id}/objects`, {
          method: 'POST',
          body: JSON.stringify({
            label,
            model_class_name: clsName === NEW_KIND ? label : clsName,
            ...values,
            seg_mask_json: segPoly,
            ...look,
            registration_mode: segPoly ? 'SEGMENTED' : 'MANUAL',
            reason: '물체 등록',
          }),
        });
      setMsg(`${adding ? '모습을 더하는' : '물체 등록'} 결재를 올렸습니다. 승인되면 반영됩니다.${r?.look_note ? ` ${r.look_note}` : ''}`);
      setLabel('');
      setSegPoly(null);
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-slate-900">{zone?.zone.name} 물체 등록</h1>
        <div className="flex gap-1 bg-white border border-slate-200 rounded-lg p-1 text-xs">
          {([['manual', '직접 입력'], ['segment', '사진에서 고르기'], ['dataset', '학습 자료']] as const).map(([k, lbl]) => (
            <button key={k} onClick={() => setMode(k)} className={`px-3 py-1 rounded-md font-medium ${mode === k ? 'bg-sky-600 text-white' : 'text-slate-600'}`}>{lbl}</button>
          ))}
        </div>
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <div className="grid lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500 mb-2">
            {mode === 'segment' ? '사진에서 물건의 가운데를 찍으면 윤곽을 찾아 줍니다.' : '기준 이미지 미리보기'}
          </div>
          <PointPicker assetId={zone?.latest_raw_asset_id} alt="점검 사진" points={segPoly || []} onPoint={onClickSegment} onMove={(i, p) => setSegPoly((poly) => poly && poly.map((q, n) => (n === i ? p : q)))} />
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          {mode !== 'dataset' ? (
            <form onSubmit={submitObject} className="space-y-3 text-xs">
              <h2 className="text-sm font-bold text-slate-800">물체 정보 (결재 승인 후 운영 반영)</h2>
              {mode === 'segment' && registered.length > 0 && (
                <label className="block">등록할 것
                  <select className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={target} onChange={(e) => setTarget(e.target.value)}>
                    <option value="">새 물체</option>
                    {registered.map((o: any) => <option key={o.id} value={o.id}>{o.label}의 다른 면</option>)}
                  </select>
                </label>
              )}
              {!adding && <>
              <label className="block">물체명<input required className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="예: 비상 소화기 A" /></label>
              <label className="block">종류
                <select className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={clsName} onChange={(e) => setClsName(e.target.value)}>
                  {OBJECT_CLASSES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                  <option value={NEW_KIND}>목록에 없음 (적은 이름을 그대로 씀)</option>
                </select>
              </label>
              {clsName === NEW_KIND && <p className="font-semibold text-amber-800">모델이 배우지 않은 물건입니다. 사진에서 윤곽을 골라야 등록할 수 있고, 등록한 면이 보일 때만 찾습니다. 안 보인다고 '없음'으로 알리지는 않습니다.</p>}
              {fields}
              <p className="text-slate-500">수량을 넣으면 수량 규칙을 함께 만듭니다. 쌓이거나 가려져 보이지 않는 물건은 세지 못합니다.</p>
              </>}
              {segPoly && (
                <div className="rounded bg-emerald-50 border border-emerald-200 p-2 text-emerald-800">
                  파란 윤곽이 물건과 맞는지 보세요. 흰 점을 끌어 고치거나 다른 곳을 다시 찍을 수 있습니다. ·{' '}
                  <button type="button" onClick={() => setSegPoly(null)} className="underline">윤곽 지우기</button>
                </div>
              )}
              {mode === 'segment' && <p className="text-slate-500">윤곽 안쪽의 모습을 저장해 두고 점검 사진에서 같은 면을 찾습니다. 상표나 글자, 무늬가 잘 보이는 면을 고르세요. 바코드나 공용 주의 스티커처럼 다른 물건에도 붙은 것만 보이는 면은 피하고, 윤곽을 바닥에 닿는 곳까지 넣어야 위치를 맞게 잽니다. 틈으로 비치는 바닥은 빼세요. 민무늬이거나 멀리 작게 보이면 찾지 못할 수 있습니다.</p>}
              <button disabled={!segPoly && (adding || clsName === NEW_KIND)} className="w-full rounded-lg bg-sky-600 py-2 font-semibold text-white hover:bg-sky-700 disabled:opacity-50">{adding ? '모습 더하기 결재 올리기' : '등록 결재 올리기'}</button>
            </form>
          ) : (
            <DatasetUpload />
          )}
        </div>
      </div>
    </div>
  );
}
