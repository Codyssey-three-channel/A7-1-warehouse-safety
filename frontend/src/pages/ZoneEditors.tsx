// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { FormEvent, useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiFetch, getSavedUser } from '../lib/api';
import { className, DAYS, OBJECT_CLASSES, ROLES, RULE_TYPES } from '../lib/labels';
import Looks from '../components/Looks';
import PointPicker, { addPoint, Point } from '../components/PointPicker';
import SafetyLine, { FloorPhoto } from '../components/SafetyLine';

export const input = 'w-full rounded border border-slate-300 px-2 py-1 mt-0.5';
const card = 'rounded-xl border border-slate-200 bg-white p-4 shadow-sm text-xs space-y-2';
const primary = 'w-full rounded bg-sky-600 py-1.5 font-semibold text-white hover:bg-sky-700 disabled:opacity-50';

type Done = (message: string) => void;

export const SUBMITTED = '결재를 올렸습니다. 승인되면 반영됩니다.';
const optional = (v: string) => (v === '' ? null : Number(v));

function useSubmit(done: Done) {
  return async (path: string, method: string, body: object) => {
    try {
      await apiFetch(path, { method, body: JSON.stringify(body) });
      done(SUBMITTED);
      return true;
    } catch (e: any) {
      done(`오류: ${e.message}`);
      return false;
    }
  };
}

/** 고친 값만 모은다. 결재 문서에 바뀐 값만 보이게 한다. */
function changed(before: Record<string, any>, after: Record<string, any>) {
  return Object.fromEntries(Object.entries(after).filter(([k, v]) => v !== before[k]));
}

function Num({ label, value, onChange, min = 0, required = false }: { label: string; value: string; onChange: (v: string) => void; min?: number; required?: boolean }) {
  return <label className="block">{label}<input type="number" min={min} required={required} className={input} value={value} onChange={(e) => onChange(e.target.value)} /></label>;
}

/** 구역 상세에서 안전 거리를 그리는 데 필요한 것. */
export const floorPhoto = (detail: any): FloorPhoto => ({ assetId: detail?.latest_raw_asset_id, polygon: detail?.zone?.polygon_json || [], matrix: detail?.calibration?.homography_matrix_json });

/** 안전 거리를 재는 쪽. 비워 둘 자리는 바깥, 중요한 지정석은 안쪽이고 일반 지정석과 수량 규칙은 쓰지 않는다. */
export function marginSide(ruleType: string, important: boolean): 'out' | 'in' | null {
  if (ruleType === 'KEEP_OUT') return 'out';
  return ruleType === 'KEEP_IN' && important ? 'in' : null;
}

export function RuleEditor({ detail, rule, onDone }: { detail: any; rule: any; onDone: Done }) {
  const zoneId = detail.zone.id;
  const important = detail.zone.is_priority_safety || (detail.objects || []).some((o: any) => o.is_active && o.importance === 'HIGH' && (rule.target_classes_json || []).includes(o.model_class_name));
  const side = marginSide(rule.rule_type, important);
  const submit = useSubmit(onDone);
  const keys = ['check_interval_sec', 'safety_margin_cm', 'boundary_tolerance_cm', 'violation_alert_sec', 'sustained_alert_sec', 'cooldown_sec'] as const;
  const [form, setForm] = useState(() => Object.fromEntries(keys.map((k) => [k, String(rule[k])])) as Record<(typeof keys)[number], string>);
  const [other, setOther] = useState<boolean>(rule.check_other_items);
  const labels = { check_interval_sec: '점검 주기(초). 카메라는 맡은 규칙 가운데 가장 짧은 값으로 찍습니다', safety_margin_cm: '안전 거리(cm)', boundary_tolerance_cm: '경계로 볼 폭(cm)', violation_alert_sec: '이탈·걸침 알림까지(초)', sustained_alert_sec: '비거나 부족할 때 알림까지(초)', cooldown_sec: '같은 알림을 다시 낼 때까지(초)' };
  const changes = changed(rule, { ...Object.fromEntries(keys.map((k) => [k, Number(form[k])])), check_other_items: other });

  return (
    <form onSubmit={(e) => { e.preventDefault(); submit(`/zones/${zoneId}/rules/${rule.id}`, 'PATCH', changes); }} className="space-y-1.5 border-t border-slate-100 pt-2">
      {keys.map((k) => <Num key={k} label={labels[k]} required min={k === 'check_interval_sec' ? 1 : 0} value={form[k]} onChange={(v) => setForm({ ...form, [k]: v })} />)}
      {side && <SafetyLine photo={floorPhoto(detail)} inward={side === 'in'} cm={form.safety_margin_cm} onCm={(v) => setForm((x) => ({ ...x, safety_margin_cm: v }))} />}
      {rule.rule_type === 'KEEP_IN' && !side && <p className="text-slate-600">일반 지정석은 그은 선 그대로 판정하고 안전 거리를 쓰지 않습니다.</p>}
      <label className="flex items-center gap-2"><input type="checkbox" checked={other} onChange={(e) => setOther(e.target.checked)} />다른 물건이 놓였는지도 확인</label>
      <button disabled={!Object.keys(changes).length} className={primary}>변경 결재 올리기</button>
    </form>
  );
}

const emptyObject = { importance: 'NORMAL', expected_qty: null, max_qty: null, is_hazardous: false, safety_margin_cm: null };

export function useObjectFields(before: Record<string, any> = emptyObject, detail?: any) {
  const text = (v: any) => (v === null || v === undefined ? '' : String(v));
  const [f, setF] = useState({ importance: before.importance, expected_qty: text(before.expected_qty), max_qty: text(before.max_qty), is_hazardous: before.is_hazardous, safety_margin_cm: text(before.safety_margin_cm) });
  const values = { importance: f.importance, expected_qty: optional(f.expected_qty), max_qty: optional(f.max_qty), is_hazardous: f.is_hazardous, safety_margin_cm: optional(f.safety_margin_cm) };
  const important = f.importance === 'HIGH' || !!detail?.zone?.is_priority_safety;
  const sides = (detail?.rules || []).map((r: any) => marginSide(r.rule_type, important));
  const side = sides.includes('out') ? 'out' : sides.find(Boolean);
  const fields = (
    <>
      <label className="block">중요도
        <select className={input} value={f.importance} onChange={(e) => setF({ ...f, importance: e.target.value })}>
          <option value="NORMAL">일반</option>
          <option value="HIGH">중요 (소화기, 위험물 등)</option>
        </select>
      </label>
      <Num label="최소 수량 (비우면 세지 않고, 비었을 때만 알림)" min={1} value={f.expected_qty} onChange={(v) => setF({ ...f, expected_qty: v })} />
      <Num label="최대 수량 (비우면 제한 없음)" min={1} value={f.max_qty} onChange={(v) => setF({ ...f, max_qty: v })} />
      <Num label="안전 거리(cm) (비우면 구역 규칙의 값)" value={f.safety_margin_cm} onChange={(v) => setF({ ...f, safety_margin_cm: v })} />
      {side && <SafetyLine photo={floorPhoto(detail)} inward={side === 'in'} cm={f.safety_margin_cm} onCm={(v) => setF((x) => ({ ...x, safety_margin_cm: v }))} />}
      <label className="flex items-center gap-2"><input type="checkbox" checked={f.is_hazardous} onChange={(e) => setF({ ...f, is_hazardous: e.target.checked })} />위험물</label>
    </>
  );
  return { values, fields };
}

export function ObjectEditor({ object, detail, onDone }: { object: any; detail: any; onDone: Done }) {
  const submit = useSubmit(onDone);
  const { values, fields } = useObjectFields(object, detail);
  const changes = changed(object, values);
  return (
    <form onSubmit={(e) => { e.preventDefault(); submit(`/objects/${object.id}`, 'PATCH', changes); }} className="space-y-1.5 border-t border-slate-100 pt-2">
      {fields}
      <button disabled={!Object.keys(changes).length} className={primary}>변경 결재 올리기</button>
      {object.looks_json?.length > 0 && (
        <Looks ids={object.looks_json} label={(_, i) => `모습 ${i + 1}`} action={(id) => <button type="button" onClick={() => submit(`/objects/${object.id}`, 'PATCH', { remove_look: id, reason: '등록한 모습 지우기' })} className="ml-1 text-red-700 underline">지우기</button>} />
      )}
      <button type="button" onClick={() => submit(`/objects/${object.id}`, 'PATCH', { is_active: false, reason: '등록 해제' })} className="w-full rounded border border-red-300 py-1.5 font-semibold text-red-700">등록 해제 결재 올리기</button>
    </form>
  );
}

export function ZoneEditor({ detail, onDone }: { detail: any; onDone: Done }) {
  const submit = useSubmit(onDone);
  const zone = detail.zone;
  const manager = (getSavedUser()?.roles || []).some((r: string) => ['SITE_ADMIN', 'FIELD_MANAGER', 'SAFETY_OFFICER'].includes(r));
  const [priority, setPriority] = useState<boolean>(zone.is_priority_safety);
  const [points, setPoints] = useState<Point[]>(zone.polygon_json);
  const [redraw, setRedraw] = useState(false);
  const moved = redraw && points.length === 4;
  const changes = { ...changed(zone, { is_priority_safety: priority }), ...(moved ? { polygon_json: points } : {}) };
  return (
    <div className={card}>
      <h2 className="text-sm font-bold text-slate-800">구역 바꾸기</h2>
      <label className="flex items-center gap-2"><input type="checkbox" checked={priority} onChange={(e) => setPriority(e.target.checked)} />중요 구역 (소화기, 비상구, 위험물 구역)</label>
      {manager && !redraw && <button type="button" onClick={() => { setRedraw(true); setPoints([]); }} className="w-full rounded border border-slate-300 py-1.5 font-semibold">구역 점 4개 다시 찍기</button>}
      {redraw && (
        <>
          <p className="text-slate-600">사진에서 구역의 네 모서리를 차례로 누르세요. ({points.length}/4)</p>
          <PointPicker assetId={detail.latest_raw_asset_id} alt="구역을 그릴 사진" points={points} onPoint={(p) => setPoints(addPoint(points, p))} />
        </>
      )}
      <button disabled={!Object.keys(changes).length} onClick={() => submit(`/zones/${zone.id}`, 'PATCH', changes)} className={primary}>변경 결재 올리기</button>
    </div>
  );
}

export function ScheduleEditor({ zoneId, schedules, onDone }: { zoneId: string; schedules: any[]; onDone: Done }) {
  const submit = useSubmit(onDone);
  const [rows, setRows] = useState(() => DAYS.map((_, day) => {
    const s = schedules.find((x) => x.day_of_week === day && x.mode === 'ALERT_ON');
    return { on: !!s, start_time: s?.start_time || '07:00', end_time: s?.end_time || '19:00' };
  }));
  const set = (day: number, v: object) => setRows(rows.map((r, i) => (i === day ? { ...r, ...v } : r)));
  const body = rows.flatMap((r, day) => (r.on ? [{ day_of_week: day, start_time: r.start_time, end_time: r.end_time }] : []));
  return (
    <form onSubmit={(e) => { e.preventDefault(); submit(`/zones/${zoneId}/schedules`, 'PUT', { schedules: body }); }} className="space-y-1.5 border-t border-slate-100 pt-2">
      {rows.map((r, day) => (
        <div key={day} className="flex items-center gap-2">
          <label className="flex w-12 items-center gap-1"><input type="checkbox" checked={r.on} onChange={(e) => set(day, { on: e.target.checked })} />{DAYS[day]}</label>
          <input type="time" aria-label={`${DAYS[day]} 시작`} disabled={!r.on} required className="rounded border border-slate-300 px-1 py-0.5 disabled:opacity-40" value={r.start_time} onChange={(e) => set(day, { start_time: e.target.value })} />~
          <input type="time" aria-label={`${DAYS[day]} 끝`} disabled={!r.on} required className="rounded border border-slate-300 px-1 py-0.5 disabled:opacity-40" value={r.end_time} onChange={(e) => set(day, { end_time: e.target.value })} />
        </div>
      ))}
      <button disabled={!body.length} className={primary}>운영 시간 결재 올리기</button>
    </form>
  );
}

export function AssignmentEditor({ zoneId, assignments, onDone }: { zoneId: string; assignments: any[]; onDone: Done }) {
  const submit = useSubmit(onDone);
  const [users, setUsers] = useState<any[]>([]);
  const [roles, setRoles] = useState<Record<string, string>>(() => Object.fromEntries(assignments.map((a) => [a.user_id, a.role])));
  useEffect(() => {
    apiFetch<any[]>('/users').then((us) => setUsers(us.filter((u) => u.is_active)));
  }, []);
  const body = users.flatMap((u) => (roles[u.id] ? [{ user_id: u.id, role: roles[u.id] }] : []));
  const ok = body.filter((a) => a.role === 'PRIMARY').length === 1;
  return (
    <form onSubmit={(e) => { e.preventDefault(); submit(`/zones/${zoneId}/assignments`, 'PUT', { assignments: body }); }} className="space-y-1.5 border-t border-slate-100 pt-2">
      {users.map((u) => (
        <label key={u.id} className="flex items-center justify-between gap-2">{u.name}
          <select className="rounded border border-slate-300 px-1 py-0.5" value={roles[u.id] || ''} onChange={(e) => setRoles({ ...roles, [u.id]: e.target.value })}>
            <option value="">맡지 않음</option>
            {Object.entries(ROLES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
      ))}
      {!ok && <p className="text-red-700">주 담당자를 한 명 고르세요.</p>}
      <button disabled={!ok} className={primary}>담당자 결재 올리기</button>
    </form>
  );
}

export function ZoneCreatePage() {
  const navigate = useNavigate();
  const [cams, setCams] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [points, setPoints] = useState<Point[]>([]);
  const [f, setF] = useState({ camera_id: '', name: '', assignee_user_id: '', rule_type: 'KEEP_IN', safety_margin_cm: '', is_priority_safety: false });
  const [classes, setClasses] = useState<string[]>([]);
  const submit = useSubmit(setMsg);

  useEffect(() => {
    apiFetch<any[]>('/cameras').then((cs) => { setCams(cs); setF((x) => ({ ...x, camera_id: cs[0]?.id || '' })); });
    apiFetch<any[]>('/users').then((us) => setUsers(us.filter((u) => u.is_active)));
  }, []);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    const ok = await submit('/zones', 'POST', { ...f, safety_margin_cm: Number(f.safety_margin_cm), polygon_json: points, target_classes: classes });
    if (ok) navigate('/approvals');
  }

  const cam = cams.find((c) => c.id === f.camera_id);
  const side = marginSide(f.rule_type, f.is_priority_safety);
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">구역 등록</h1>
      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}
      <div className="grid lg:grid-cols-3 gap-4">
        <div className={`lg:col-span-2 ${card}`}>
          <p className="text-slate-600">사진에서 구역의 네 모서리를 차례로 누르세요. ({points.length}/4)</p>
          <PointPicker assetId={cam?.photo_asset_id} alt="구역을 그릴 사진" points={points} onPoint={(p) => setPoints(addPoint(points, p))} />
          {cam && cam.calibration.mode !== 'HOMOGRAPHY' && <p className="font-semibold text-red-700">이 카메라는 바닥 거리 보정을 하지 않아 안전 거리가 정확하지 않습니다.</p>}
        </div>
        <form onSubmit={onSubmit} className={card}>
          <label className="block">카메라<select required className={input} value={f.camera_id} onChange={(e) => { setF({ ...f, camera_id: e.target.value }); setPoints([]); }}>{cams.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label className="block">구역 이름<input required maxLength={120} className={input} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="예: 소화기 앞" /></label>
          <label className="block">쓰임<select className={input} value={f.rule_type} onChange={(e) => setF({ ...f, rule_type: e.target.value })}>{['KEEP_IN', 'KEEP_OUT'].map((k) => <option key={k} value={k}>{RULE_TYPES[k]}</option>)}</select></label>
          <fieldset><legend>{f.rule_type === 'KEEP_IN' ? '있어야 하는 물건' : '있으면 안 되는 물건'}</legend>
            <div className="grid grid-cols-2 gap-1">
              {OBJECT_CLASSES.map(([k]) => <label key={k} className="flex items-center gap-1.5"><input type="checkbox" checked={classes.includes(k)} onChange={(e) => setClasses(e.target.checked ? [...classes, k] : classes.filter((c) => c !== k))} />{className(k)}</label>)}
            </div>
          </fieldset>
          <Num label="안전 거리(cm)" required value={f.safety_margin_cm} onChange={(v) => setF({ ...f, safety_margin_cm: v })} />
          {side && points.length === 4 && cam && <SafetyLine photo={{ assetId: cam.photo_asset_id, polygon: points, matrix: cam.calibration.homography_matrix_json }} inward={side === 'in'} cm={f.safety_margin_cm} onCm={(v) => setF((x) => ({ ...x, safety_margin_cm: v }))} />}
          <label className="block">주 담당자<select required className={input} value={f.assignee_user_id} onChange={(e) => setF({ ...f, assignee_user_id: e.target.value })}><option value="">고르세요</option>{users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</select></label>
          <label className="flex items-center gap-2"><input type="checkbox" checked={f.is_priority_safety} onChange={(e) => setF({ ...f, is_priority_safety: e.target.checked })} />중요 구역 (소화기, 비상구, 위험물 구역)</label>
          <button disabled={points.length !== 4 || !classes.length} className={primary}>구역 등록 결재 올리기</button>
        </form>
      </div>
    </div>
  );
}

export function CameraCreateForm({ onDone }: { onDone: Done }) {
  const submit = useSubmit(onDone);
  const empty = { facility_name: '', line_name: '', name: '', channel: '' };
  const [f, setF] = useState(empty);
  return (
    <form onSubmit={async (e) => { e.preventDefault(); if (await submit('/cameras', 'POST', { ...f, channel: f.channel || null })) setF(empty); }} className={card}>
      <h2 className="text-sm font-bold text-slate-800">카메라 등록</h2>
      <label className="block">건물<input required className={input} value={f.facility_name} onChange={(e) => setF({ ...f, facility_name: e.target.value })} placeholder="예: 1동" /></label>
      <label className="block">라인<input required className={input} value={f.line_name} onChange={(e) => setF({ ...f, line_name: e.target.value })} placeholder="예: A라인" /></label>
      <label className="block">카메라 이름<input required className={input} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      <label className="block">채널 (선택)<input className={input} value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })} /></label>
      <button className={primary}>카메라 등록 결재 올리기</button>
    </form>
  );
}
