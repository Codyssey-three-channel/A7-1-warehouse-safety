// 참고한 원본 (표: docs/code_origins.md)
// - 세 저장소를 합치면서 새로 만들었다.
import { FormEvent, Fragment, useEffect, useRef, useState } from 'react';
import { apiFetch, DOC_TYPE_LABELS, formatKST, kstDate, query, ROLE_LABELS } from '../lib/api';
import { CHANNELS, LEVELS, STEP_TYPES } from '../lib/labels';

const box = 'rounded border border-slate-300 bg-white px-2 py-1';
const APPROVERS = Object.entries(ROLE_LABELS).filter(([k]) => k !== 'VIEWER');

type Step = { step_type: string; assignee_ref: string; due_hours: number; escalate_to_ref: string | null };

/** 결재선 하나를 고쳐 결재로 올린다. */
export function TemplateEditor({ template, onDone, onCancel }: { template: any; onDone: (m: string) => void; onCancel: () => void }) {
  const before: Step[] = template.steps.map(({ step_type, assignee_ref, due_hours, escalate_to_ref }: Step) => ({ step_type, assignee_ref, due_hours, escalate_to_ref }));
  const [steps, setSteps] = useState<Step[]>(before);
  const [err, setErr] = useState<string | null>(null);
  const set = (i: number, change: Partial<Step>) => setSteps(steps.map((s, n) => (n === i ? { ...s, ...change } : s)));

  async function save() {
    try {
      await apiFetch(`/approval-templates/${template.id}`, { method: 'PUT', body: JSON.stringify({ steps }) });
      onDone(`${template.name} 결재선 변경을 결재로 올렸습니다. 승인되면 그 뒤에 올리는 문서부터 적용합니다.`);
    } catch (e: any) {
      setErr(e.message);
    }
  }

  return (
    <div className="space-y-2 rounded-lg border border-sky-200 bg-sky-50 p-3">
      {steps.map((s, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          <span className="w-4 text-slate-500">{i + 1}</span>
          <select aria-label={`${i + 1}단계 종류`} className={box} value={s.step_type} onChange={(e) => set(i, { step_type: e.target.value })}>
            {['REVIEW', 'AGREE', 'FINAL_APPROVE', 'CC'].map((k) => <option key={k} value={k}>{STEP_TYPES[k]}</option>)}
          </select>
          <select aria-label={`${i + 1}단계 역할`} className={box} value={s.assignee_ref} onChange={(e) => set(i, { assignee_ref: e.target.value })}>
            {Object.entries(ROLE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          {s.step_type !== 'CC' && (
            <>
              <label>기한 <input type="number" min={1} max={720} className={`${box} w-16`} value={s.due_hours || ''} onChange={(e) => set(i, { due_hours: Number(e.target.value) })} />시간</label>
              <label>넘기면 <select className={box} value={s.escalate_to_ref || 'SITE_ADMIN'} onChange={(e) => set(i, { escalate_to_ref: e.target.value })}>{APPROVERS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>에게</label>
            </>
          )}
          <button type="button" aria-label={`${i + 1}단계 빼기`} onClick={() => setSteps(steps.filter((_, n) => n !== i))} className="text-red-700 hover:underline">빼기</button>
        </div>
      ))}
      <p className="text-slate-600">위에서부터 차례로 결재합니다. 최종 결재는 하나이고 참조를 뺀 마지막 단계여야 합니다.</p>
      {err && <p role="alert" className="text-red-700">{err}</p>}
      <div className="flex gap-2">
        <button type="button" onClick={() => setSteps([{ step_type: 'REVIEW', assignee_ref: 'SAFETY_OFFICER', due_hours: 24, escalate_to_ref: 'SITE_ADMIN' }, ...steps])} className={box}>맨 앞에 단계 더하기</button>
        <button type="button" disabled={JSON.stringify(steps) === JSON.stringify(before)} onClick={save} className="rounded bg-sky-600 px-3 py-1 font-semibold text-white disabled:opacity-40">변경 결재 올리기</button>
        <button type="button" onClick={onCancel} className="px-2 text-slate-600 hover:underline">닫기</button>
      </div>
    </div>
  );
}

/** 자리를 비우는 동안 내 결재를 대신할 사람을 정한다. */
export function DelegationForm({ users, meId, onDone }: { users: any[]; meId?: string; onDone: (m: string) => void }) {
  const empty = { delegate_user_id: '', doc_type: '', from: kstDate(), to: kstDate(), reason: '' };
  const [f, setF] = useState(empty);
  const cls = 'mt-0.5 w-full rounded border border-slate-300 px-2 py-1.5';

  async function add(e: FormEvent) {
    e.preventDefault();
    try {
      await apiFetch('/approval-delegations', {
        method: 'POST',
        body: JSON.stringify({ delegate_user_id: f.delegate_user_id, doc_type: f.doc_type || null, valid_from: `${f.from}T00:00:00+09:00`, valid_to: `${f.to}T23:59:59+09:00`, reason: f.reason || '부재중 대리 결재' }),
      });
      setF(empty);
      onDone('대리 결재를 등록했습니다.');
    } catch (err: any) {
      onDone(`오류: ${err.message}`);
    }
  }

  return (
    <form onSubmit={add} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2 text-xs">
      <h2 className="text-sm font-bold text-slate-800">내 결재를 대신할 사람</h2>
      <label className="block">대신할 사람
        <select required className={cls} value={f.delegate_user_id} onChange={(e) => setF({ ...f, delegate_user_id: e.target.value })}>
          <option value="">고르세요</option>
          {users.filter((u) => u.is_active && u.id !== meId).map((u) => <option key={u.id} value={u.id}>{u.name} ({(u.roles || []).map((r: string) => ROLE_LABELS[r] || r).join(', ')})</option>)}
        </select>
      </label>
      <label className="block">문서 종류
        <select className={cls} value={f.doc_type} onChange={(e) => setF({ ...f, doc_type: e.target.value })}>
          <option value="">모든 문서</option>
          {Object.entries(DOC_TYPE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </label>
      <div className="grid grid-cols-2 gap-2">
        <label>시작일<input required type="date" min={kstDate()} className={cls} value={f.from} onChange={(e) => setF({ ...f, from: e.target.value, to: e.target.value > f.to ? e.target.value : f.to })} /></label>
        <label>마지막 날<input required type="date" min={f.from} className={cls} value={f.to} onChange={(e) => setF({ ...f, to: e.target.value })} /></label>
      </div>
      <label className="block">이유<input className={cls} value={f.reason} maxLength={500} onChange={(e) => setF({ ...f, reason: e.target.value })} placeholder="예: 출장" /></label>
      <button className="w-full rounded bg-sky-600 py-1.5 font-semibold text-white">대리 결재 등록</button>
    </form>
  );
}

export function delegationState(d: any, now = Date.now()): '적용 중' | '예정' | '끝남' {
  if (!d.is_active || now > Date.parse(d.valid_to)) return '끝남';
  return now < Date.parse(d.valid_from) ? '예정' : '적용 중';
}

/** 알림 정책 한 단계를 고쳐 결재로 올린다. */
export function PolicyEditor({ policy, onDone, onCancel }: { policy: any; onDone: (m: string) => void; onCancel: () => void }) {
  const [channels, setChannels] = useState<string[]>(policy.channels_json);
  const [remind, setRemind] = useState(policy.remind_interval_sec / 60);
  const [escalate, setEscalate] = useState(policy.escalate_after_sec / 60);
  const [role, setRole] = useState(policy.escalation_target_role);
  const [err, setErr] = useState<string | null>(null);
  const priority = policy.alert_level === 'PRIORITY';

  async function save(e: FormEvent) {
    e.preventDefault();
    const all: Record<string, any> = { channels_json: channels, remind_interval_sec: Math.round(remind * 60), escalate_after_sec: Math.round(escalate * 60), escalation_target_role: role };
    const changes = Object.fromEntries(Object.entries(all).filter(([k, v]) => JSON.stringify(v) !== JSON.stringify(policy[k])));
    if (!Object.keys(changes).length) return setErr('바꾼 값이 없습니다.');
    try {
      await apiFetch(`/notification-policies/${policy.id}`, { method: 'PATCH', body: JSON.stringify(changes) });
      onDone(`'${LEVELS[policy.alert_level]}' 알림 정책 변경을 결재로 올렸습니다. 승인되면 적용합니다.`);
    } catch (e2: any) {
      setErr(e2.message);
    }
  }

  return (
    <form onSubmit={save} className="space-y-2 rounded border border-sky-200 bg-sky-50 p-2.5">
      <div className="font-bold">{LEVELS[policy.alert_level]}</div>
      <div className="flex gap-3">
        {Object.entries(CHANNELS).map(([k, v]) => (
          <label key={k} className="flex items-center gap-1">
            <input type="checkbox" disabled={k === 'SSE'} checked={channels.includes(k)} onChange={(e) => setChannels(Object.keys(CHANNELS).filter((c) => (c === k ? e.target.checked : channels.includes(c))))} />{v}
          </label>
        ))}
      </div>
      <label className="block">다시 알리는 간격 <input type="number" required min={1} max={1440} step="any" className={`${box} w-20`} value={remind || ''} onChange={(e) => setRemind(Number(e.target.value))} />분</label>
      {priority && (
        <label className="block">처리되지 않으면 <input type="number" required min={1} step="any" className={`${box} w-20`} value={escalate || ''} onChange={(e) => setEscalate(Number(e.target.value))} />분 뒤{' '}
          <select aria-label="상급자" className={box} value={role} onChange={(e) => setRole(e.target.value)}>{APPROVERS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>에게도 알림
        </label>
      )}
      {err && <p role="alert" className="text-red-700">{err}</p>}
      <button className="rounded bg-sky-600 px-3 py-1 font-semibold text-white">변경 결재 올리기</button>
      <button type="button" onClick={onCancel} className="px-2 text-slate-600 hover:underline">닫기</button>
    </form>
  );
}

const text = (v: any) => (v === undefined || v === null ? '없음' : typeof v === 'object' ? JSON.stringify(v) : String(v));

/** 사진 파기 담당자. 관리자 한 사람을 고르면 바로 반영한다. */
export function DisposalManager({ users, onDone }: { users: any[]; onDone: (m: string) => void }) {
  const [id, setId] = useState<string | null | undefined>(undefined); // undefined: 아직 읽지 않음
  const admins = users.filter((u) => u.is_active && u.roles?.includes('SITE_ADMIN'));

  useEffect(() => {
    apiFetch<any[]>('/sites').then((s) => setId(s[0]?.disposal_manager_id ?? null)).catch((e) => onDone(`오류: ${e.message}`));
  }, [users]);

  async function save(user_id: string) {
    try {
      await apiFetch('/sites/disposal-manager', { method: 'PUT', body: JSON.stringify({ user_id }) });
      setId(user_id);
      onDone('사진 파기 담당자를 바꿨습니다. 다음에 지우는 사진부터 감사 기록에 남습니다.');
    } catch (e: any) {
      onDone(`오류: ${e.message}`);
    }
  }

  return (
    <div className="mt-3 border-t border-slate-200 pt-2 text-xs">
      <label className="flex items-center justify-between gap-2 font-bold text-slate-700">사진 파기 담당자
        <select className={box} value={id ?? ''} disabled={id === undefined} onChange={(e) => save(e.target.value)}>
          <option value="" disabled>고르세요</option>
          {admins.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
      </label>
      {id === null && <p role="alert" className="mt-1 text-red-700">담당자가 없습니다. 사진은 기한대로 지워지지만 책임자가 기록되지 않습니다.</p>}
      <p className="mt-1 text-slate-500">기한이 지난 사진은 자동으로 지우고, 파일 이름과 담당자를 감사 기록에 남깁니다. 담당자는 자동 삭제가 잘 되는지 확인합니다.</p>
    </div>
  );
}

/** 감사 기록. 기간과 사람으로 거르고 한 줄을 누르면 바뀌기 전과 뒤의 값을 보여 준다. */
export function AuditLog({ users }: { users: any[] }) {
  const [f, setF] = useState({ date_from: '', date_to: '', actor_id: '' });
  const [rows, setRows] = useState<any[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const last = useRef(0);
  const show = (key: string, v: any) => (key === 'disposal_manager_id' ? (v ? users.find((u) => u.id === v)?.name || v : '정하지 않음') : text(v));

  useEffect(() => {
    const id = ++last.current;
    apiFetch<any[]>(`/audit-logs?${query(f)}`).then((list) => {
      if (id !== last.current) return;
      setRows(list);
      setErr(null);
    }).catch((e) => id === last.current && setErr(e.message));
  }, [f, users]);

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm overflow-x-auto text-xs">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h2 className="mr-auto text-sm font-bold text-slate-800">감사 기록 <span className="text-xs font-normal text-slate-500">최근 100건 · 고치거나 지울 수 없습니다</span></h2>
        <select aria-label="한 사람" className={box} value={f.actor_id} onChange={(e) => setF({ ...f, actor_id: e.target.value })}>
          <option value="">모든 사람</option>
          <option value="system">시스템</option>
          {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        <input type="date" aria-label="기록 시작일" className={box} value={f.date_from} max={f.date_to || undefined} onChange={(e) => setF({ ...f, date_from: e.target.value })} />
        ~
        <input type="date" aria-label="기록 끝일" className={box} value={f.date_to} min={f.date_from || undefined} onChange={(e) => setF({ ...f, date_to: e.target.value })} />
      </div>
      {err && <p role="alert" className="mb-2 text-red-700">{err}</p>}
      <table className="w-full text-left">
        <thead className="bg-slate-50 border-b border-slate-200"><tr><th className="px-2 py-1.5">시각</th><th className="px-2 py-1.5">한 사람</th><th className="px-2 py-1.5">한 일</th><th className="px-2 py-1.5">대상</th><th /></tr></thead>
        <tbody className="divide-y divide-slate-100">
          {rows.length === 0 && <tr><td colSpan={5} className="px-2 py-6 text-center text-slate-500">조건에 맞는 기록이 없습니다.</td></tr>}
          {rows.map((a) => {
            const keys = [...new Set([...Object.keys(a.before_json || {}), ...Object.keys(a.after_json || {})])];
            return (
              <Fragment key={a.id}>
                <tr>
                  <td className="px-2 py-1.5 text-slate-500">{formatKST(a.created_at)}</td>
                  <td className="px-2 py-1.5">{a.actor_name}</td>
                  <td className="px-2 py-1.5 font-mono text-[11px]">{a.action}</td>
                  <td className="px-2 py-1.5">{a.resource_type}</td>
                  <td className="px-2 py-1.5 text-right">{keys.length > 0 && <button aria-expanded={open === a.id} onClick={() => setOpen(open === a.id ? null : a.id)} className="whitespace-nowrap text-sky-700 hover:underline">{open === a.id ? '접기' : '값 보기'}</button>}</td>
                </tr>
                {open === a.id && (
                  <tr><td colSpan={5} className="bg-slate-50 px-2 py-2">
                    <table className="w-full text-left"><thead><tr><th className="px-2 py-1">항목</th>{a.before_json && <th className="px-2 py-1">바뀌기 전</th>}<th className="px-2 py-1">{a.before_json ? '바뀐 뒤' : '값'}</th></tr></thead>
                      <tbody>{keys.map((k) => <tr key={k} className="align-top"><td className="px-2 py-1">{k}</td>{a.before_json && <td className="px-2 py-1 break-all text-slate-600">{show(k, a.before_json[k])}</td>}<td className="px-2 py-1 break-all font-semibold">{show(k, a.after_json?.[k])}</td></tr>)}</tbody>
                    </table>
                  </td></tr>
                )}
              </Fragment>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
