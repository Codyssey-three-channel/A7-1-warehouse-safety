// 참고한 원본 (표: docs/code_origins.md)
// - giyeop frontend/src/pages/ApprovalAdminPages.tsx (커밋 12d669b): 이 파일의 바탕. 바뀐 줄은 A7-1-integrated의 git blame으로 본다.
import { FormEvent, Fragment, useEffect, useState } from 'react';
import { useOutletContext } from 'react-router-dom';
import { apiFetch, DOC_TYPE_LABELS, formatKST, getSavedUser, ROLE_LABELS, type UserInfo } from '../lib/api';
import ApprovalDiff from '../components/ApprovalDiff';
import { AuthImage, StatusBadge } from '../components/Common';
import { LEVELS, CHANNELS, STEP_TYPES } from '../lib/labels';
import { AuditLog, DisposalManager, DelegationForm, delegationState, PolicyEditor, TemplateEditor } from './AdminEditors';

export function ApprovalsPage() {
  const { user, refreshBadges } = useOutletContext<{ user: UserInfo | null; refreshBadges: () => void }>();
  const [tab, setTab] = useState<'inbox' | 'submitted' | 'completed' | 'rejected' | 'cc' | 'all'>('inbox');
  const [rows, setRows] = useState<any[]>([]);
  const [detail, setDetail] = useState<any | null>(null);
  const [comment, setComment] = useState('');
  const [msg, setMsg] = useState<string | null>(null);

  async function load(keepId?: string) {
    const list = await apiFetch<any[]>(`/approvals?tab=${tab}`);
    setRows(list);
    refreshBadges();
    const tid = keepId || list[0]?.id;
    if (tid) {
      setDetail(await apiFetch(`/approvals/${tid}`));
    } else {
      setDetail(null);
    }
  }

  useEffect(() => {
    load();
  }, [tab]);

  async function selectDoc(id: string) {
    setMsg(null);
    setDetail(await apiFetch(`/approvals/${id}`));
  }

  async function act(action: 'approve' | 'reject' | 'withdraw' | 'resubmit') {
    if (!detail) return;
    setMsg(null);
    try {
      const id = detail.request.id;
      if (action === 'withdraw') {
        await apiFetch(`/approvals/${id}/withdraw`, { method: 'POST' });
      } else if (action === 'resubmit') {
        await apiFetch(`/approvals/${id}/resubmit`, { method: 'POST', body: JSON.stringify({ reason: comment || '수정 재상신' }) });
      } else {
        await apiFetch(`/approvals/${id}/${action}`, { method: 'POST', body: JSON.stringify({ comment }) });
      }
      setComment('');
      setMsg(`결재 처리 완료: ${action.toUpperCase()}`);
      load();
    } catch (e: any) {
      setMsg(`차단/오류: ${e.message}`);
    }
  }

  const req = detail?.request;
  const isSelfRequester = req && user && req.requester_id === user.id;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-slate-900">전자결재함 (SCR-11 · F-15)</h1>
          <p className="text-xs text-slate-500">4-eyes 본인 결재 금지 · 반려 사유 필수 · 최종 승인본 SHA-256 불변 잠금</p>
        </div>
        <div className="flex flex-wrap gap-1 bg-white border border-slate-200 rounded-lg p-1 text-xs">
          {([['inbox', '결재 대기'], ['submitted', '진행 중(상신)'], ['completed', '완료'], ['rejected', '반려/회수'], ['cc', '참조'], ['all', '전체']] as const).map(([k, lbl]) => (
            <button key={k} onClick={() => setTab(k)} className={`px-3 py-1 rounded font-semibold ${tab === k ? 'bg-sky-600 text-white' : 'text-slate-600'}`}>{lbl}</button>
          ))}
        </div>
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <div className="grid lg:grid-cols-3 gap-4">
        <div className="rounded-xl border border-slate-200 bg-white shadow-sm overflow-hidden">
          {rows.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">해당 탭에 문서가 없습니다.</div>
          ) : (
            <div className="divide-y divide-slate-100">
              {rows.map((r) => (
                <button
                  key={r.id}
                  onClick={() => selectDoc(r.id)}
                  className={`w-full text-left p-3.5 text-xs hover:bg-slate-50 transition ${req?.id === r.id ? 'bg-sky-50 border-l-4 border-sky-600' : ''}`}
                >
                  <div className="flex justify-between items-center mb-1">
                    <span className="font-semibold text-sky-700">{DOC_TYPE_LABELS[r.doc_type] || r.doc_type}</span>
                    <StatusBadge status={r.status} />
                  </div>
                  <div className="font-bold text-slate-900">{r.title}</div>
                  <div className="text-[11px] text-slate-500 mt-1">기안: {r.requester_name} · v{r.revision_no} · {formatKST(r.created_at)}</div>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          {!req ? (
            <div className="py-16 text-center text-xs text-slate-400">좌측 목록에서 결재 문서를 선택하세요.</div>
          ) : (
            <div className="space-y-4 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                <div>
                  <div className="text-sky-700 font-semibold">{DOC_TYPE_LABELS[req.doc_type] || req.doc_type} · v{req.revision_no}</div>
                  <h2 className="text-base font-bold text-slate-900">{req.title}</h2>
                  <div className="text-slate-500">기안: {req.requester_name} · 사유: {req.reason || '-'}</div>
                </div>
                <StatusBadge status={req.status} />
              </div>

              <div>
                <div className="font-bold text-slate-700 mb-2">결재선 스냅샷 진행 현황</div>
                <div className="flex flex-wrap gap-2">
                  {detail.steps.map((s: any) => (
                    <div key={s.id} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 min-w-36">
                      <div className="flex justify-between text-[11px] mb-0.5">
                        <span className="font-bold">{s.step_order}. {s.step_type}</span>
                        <StatusBadge status={s.status} />
                      </div>
                      <div className="text-slate-800">{s.assigned_user_name}</div>
                      {s.delegated_from_user_name && <div className="text-[10px] text-fuchsia-700">대결: {s.acted_by_user_name} (원결재: {s.delegated_from_user_name})</div>}
                      {s.comment && <div className="text-[10px] text-slate-500 mt-0.5">“{s.comment}”</div>}
                    </div>
                  ))}
                </div>
              </div>

              {req.draft_payload_json?.photos?.length > 0 && (
                <div>
                  <div className="font-bold text-slate-700 mb-1.5">PDF에 들어갈 사진 — 얼굴이 보이면 반려해 주세요</div>
                  <div className="grid grid-cols-2 gap-2">
                    {req.draft_payload_json.photos.map((p: any) => (
                      <figure key={p.asset_id}>
                        <AuthImage assetId={p.asset_id} alt={p.title} />
                        <figcaption className="text-[11px] text-slate-600">{p.opened_at} {p.title}</figcaption>
                      </figure>
                    ))}
                  </div>
                </div>
              )}

              <div>
                <div className="font-bold text-slate-700 mb-1.5">변경 전과 후</div>
                <ApprovalDiff req={req} />
              </div>

              {detail.snapshot && (
                <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-emerald-900">
                  <div className="font-bold">불변 스냅샷 잠금 완료 (v{detail.snapshot.revision_no})</div>
                  <div className="font-mono text-[10px] mt-0.5 break-all">SHA-256: {detail.snapshot.sha256_hash}</div>
                </div>
              )}

              {req.status === 'PENDING' && (
                <div className="pt-3 border-t border-slate-200 space-y-2">
                  <textarea rows={2} className="w-full rounded border border-slate-300 px-3 py-1.5" placeholder="결재 의견 또는 반려 사유 (반려 시 필수)" value={comment} onChange={(e) => setComment(e.target.value)} />
                  <div className="flex flex-wrap gap-2">
                    <button disabled={Boolean(isSelfRequester)} onClick={() => act('approve')} className="rounded-lg bg-emerald-600 px-4 py-2 font-semibold text-white disabled:opacity-40">
                      승인 {isSelfRequester ? '(4-eyes 본인 차단)' : ''}
                    </button>
                    <button disabled={Boolean(isSelfRequester)} onClick={() => act('reject')} className="rounded-lg bg-red-600 px-4 py-2 font-semibold text-white disabled:opacity-40">
                      반려 (사유 필수)
                    </button>
                    {isSelfRequester && (
                      <button onClick={() => act('withdraw')} className="rounded-lg border border-slate-300 bg-white px-4 py-2 font-semibold">회수</button>
                    )}
                  </div>
                </div>
              )}

              {(req.status === 'REJECTED' || req.status === 'WITHDRAWN') && isSelfRequester && (
                <button onClick={() => act('resubmit')} className="rounded-lg bg-sky-600 px-4 py-2 font-semibold text-white">수정 재상신 (v{req.revision_no + 1})</button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function ApprovalAdminPage() {
  const [tmpls, setTmpls] = useState<any[]>([]);
  const [delegs, setDelegs] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const me = getSavedUser();
  const isAdmin = !!me?.roles.includes('SITE_ADMIN');
  const canEdit = isAdmin || !!me?.roles.includes('FIELD_MANAGER');
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    const [t, d, u] = await Promise.all([
      apiFetch<any[]>('/approval-templates'),
      apiFetch<any[]>('/approval-delegations'),
      apiFetch<any[]>('/users'),
    ]);
    setTmpls(t);
    setDelegs(d);
    setUsers(u);
  }

  function done(m: string) {
    setMsg(m);
    setEditing(null);
    load();
  }

  useEffect(() => {
    load();
  }, []);

  async function endDeleg(d: any) {
    try {
      await apiFetch(`/approval-delegations/${d.id}/end`, { method: 'POST' });
      done('대리 결재를 끝냈습니다.');
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-xl font-bold text-slate-900">결재 템플릿 · 대결 위임 관리 (SCR-12 · P1)</h1>
      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}
      <div className="grid lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm overflow-x-auto">
          <h2 className="text-sm font-bold text-slate-800 mb-2">문서마다 정한 결재 순서</h2>
          <p className="mb-2 text-xs text-slate-500">결재선을 바꾸는 것도 결재를 받습니다. 이미 올린 문서는 올릴 때의 결재선을 그대로 씁니다.</p>
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200"><tr><th className="px-2 py-2">문서 유형</th><th className="px-2 py-2">정책</th><th className="px-2 py-2">결재 순서</th><th /></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {tmpls.map((t) => (
                <Fragment key={t.id}>
                  <tr>
                    <td className="px-2 py-2 font-bold">{t.name}</td>
                    <td className="px-2 py-2"><StatusBadge status={t.policy_mode} /></td>
                    <td className="px-2 py-2">{t.steps.map((s: any) => `${STEP_TYPES[s.step_type] || s.step_type}(${ROLE_LABELS[s.assignee_ref] || s.assignee_ref})`).join(' → ')}</td>
                    <td className="px-2 py-2 text-right">{canEdit && editing !== t.id && <button aria-label={`${t.name} 고치기`} onClick={() => setEditing(t.id)} className="whitespace-nowrap text-sky-700 hover:underline">고치기</button>}</td>
                  </tr>
                  {editing === t.id && <tr><td colSpan={4} className="px-2 pb-3"><TemplateEditor template={t} onDone={done} onCancel={() => setEditing(null)} /></td></tr>}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>

        <div className="space-y-3">
          <DelegationForm users={users} meId={me?.id} onDone={done} />
          <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm space-y-2 text-xs">
            <h2 className="text-sm font-bold text-slate-800">대리 결재</h2>
            {delegs.length === 0 ? <div className="text-slate-400">없음</div> : delegs.map((d) => (
              <div key={d.id} className="border-t border-slate-100 pt-1.5">
                <div className="flex justify-between gap-2"><span className="font-semibold">{d.delegator_name} → {d.delegate_name}</span><span className={delegationState(d) === '적용 중' ? 'font-semibold text-emerald-700' : 'text-slate-500'}>{delegationState(d)}</span></div>
                <div className="text-slate-600">{d.doc_type ? DOC_TYPE_LABELS[d.doc_type] || d.doc_type : '모든 문서'} · {d.reason}</div>
                <div className="text-[10px] text-slate-500">{formatKST(d.valid_from)} ~ {formatKST(d.valid_to)}</div>
                {delegationState(d) !== '끝남' && (isAdmin || d.delegator_user_id === me?.id) && <button onClick={() => endDeleg(d)} className="text-red-700 hover:underline">지금 끝내기</button>}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}

function UserForm({ onDone }: { onDone: (m: string) => void }) {
  const empty = { name: '', email: '', password: '', role: 'ZONE_ASSIGNEE' };
  const [f, setF] = useState(empty);
  const cls = 'w-full rounded border border-slate-300 px-2 py-1 mt-0.5';

  async function add(e: FormEvent) {
    e.preventDefault();
    try {
      await apiFetch('/users', { method: 'POST', body: JSON.stringify({ name: f.name, email: f.email, password: f.password, roles: [f.role] }) });
      setF(empty);
      onDone(`${f.name} 사용자를 등록했습니다.`);
    } catch (err: any) {
      onDone(`오류: ${err.message}`);
    }
  }

  return (
    <form onSubmit={add} className="mt-3 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 text-xs">
      <label>이름<input required className={cls} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></label>
      <label>이메일<input required className={cls} value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></label>
      <label>처음 비밀번호 (12자 이상)<input required type="password" autoComplete="new-password" minLength={12} className={cls} value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></label>
      <label>역할<select className={cls} value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>{Object.entries(ROLE_LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
      <button className="col-span-2 rounded bg-sky-600 py-1.5 font-semibold text-white">사용자 등록</button>
    </form>
  );
}

function SiteForm({ onDone }: { onDone: (m: string) => void }) {
  const empty = { site_name: '', admin_name: '', admin_email: '', admin_password: '' };
  const [f, setF] = useState(empty);
  const cls = 'w-full rounded border border-slate-300 px-2 py-1 mt-0.5';

  async function add(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await apiFetch<any>('/sites', { method: 'POST', body: JSON.stringify(f) });
      setF(empty);
      onDone(`${r.site_name} 사업장을 만들었습니다. ${r.admin_email} 계정으로 로그인해 카메라와 구역을 등록하세요.`);
    } catch (err: any) {
      onDone(`오류: ${err.message}`);
    }
  }

  return (
    <details className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <summary className="cursor-pointer text-sm font-bold text-slate-800">사업장 추가</summary>
      <p className="mt-1 text-xs text-slate-500">사업장마다 자료가 나뉩니다. 새 사업장은 그곳의 관리자 계정으로만 볼 수 있습니다.</p>
      <form onSubmit={add} className="mt-2 grid grid-cols-2 gap-2 text-xs">
        <label>사업장 이름<input required className={cls} value={f.site_name} onChange={(e) => setF({ ...f, site_name: e.target.value })} /></label>
        <label>관리자 이름<input required className={cls} value={f.admin_name} onChange={(e) => setF({ ...f, admin_name: e.target.value })} /></label>
        <label>관리자 이메일<input required className={cls} value={f.admin_email} onChange={(e) => setF({ ...f, admin_email: e.target.value })} /></label>
        <label>관리자의 처음 비밀번호 (12자 이상)<input required type="password" autoComplete="new-password" minLength={12} className={cls} value={f.admin_password} onChange={(e) => setF({ ...f, admin_password: e.target.value })} /></label>
        <button className="col-span-2 rounded bg-sky-600 py-1.5 font-semibold text-white">사업장 만들기</button>
      </form>
    </details>
  );
}

export function AdminPage() {
  const [users, setUsers] = useState<any[]>([]);
  const [policies, setPolicies] = useState<any[]>([]);
  const [settings, setSettings] = useState<Record<string, any>>({});
  const me = getSavedUser();
  const isAdmin = !!me?.roles.includes('SITE_ADMIN');
  const [editing, setEditing] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    const [u, p, s] = await Promise.all([
      apiFetch<any[]>('/users'),
      apiFetch<any[]>('/notification-policies'),
      apiFetch<Record<string, any>>('/settings'),
    ]);
    setUsers(u);
    setPolicies(p);
    setSettings(s);
  }

  useEffect(() => {
    load();
  }, []);

  async function setActive(u: any) {
    try {
      await apiFetch(`/users/${u.id}`, { method: 'PATCH', body: JSON.stringify({ is_active: !u.is_active }) });
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  async function runRetention() {
    try {
      const r = await apiFetch('/retention/run', { method: 'POST' });
      setMsg(`기한이 지난 파일 ${r.deleted_count}건을 지우고, 미결 건 사진 ${r.blurred_count}건의 얼굴을 가렸습니다. 기한이 지난 알림 ${r.deleted_events}건과 점검 기록 ${r.deleted_inspections}건을 지웠습니다.${r.blur_failed_count ? ` 가리지 못한 사진 ${r.blur_failed_count}건은 다음에 다시 합니다.` : ''}`);
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-slate-900">관리 · 알림 정책 · 감사 로그 (SCR-13 · F-14)</h1>
        <button onClick={runRetention} className="rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-white">기한이 지난 사진과 기록 정리</button>
      </div>
      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <div className="grid lg:grid-cols-2 gap-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="text-sm font-bold text-slate-800 mb-2">사용자</h2>
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50"><tr><th className="px-2 py-1.5">이름</th><th className="px-2 py-1.5">이메일</th><th className="px-2 py-1.5">역할</th><th /></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="px-2 py-1.5 font-semibold">{u.name}</td>
                  <td className="px-2 py-1.5 text-slate-600">{u.email}</td>
                  <td className="px-2 py-1.5">{(u.roles || []).map((r: string) => ROLE_LABELS[r] || r).join(', ')}{!u.is_active && ' (정지)'}</td>
                  <td className="px-2 py-1.5 text-right">{isAdmin && u.id !== me?.id && <button onClick={() => setActive(u)} className="whitespace-nowrap text-sky-700 hover:underline">{u.is_active ? '정지' : '다시 사용'}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {isAdmin && <UserForm onDone={(m) => { setMsg(m); load(); }} />}
          {isAdmin && users.length > 0 && <DisposalManager users={users} onDone={setMsg} />}
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h2 className="text-sm font-bold text-slate-800 mb-2">알림 정책</h2>
          <div className="space-y-1.5 text-xs mb-3">
            {policies.map((p) => (
              <div key={p.id}>
                {editing === p.id ? <PolicyEditor policy={p} onCancel={() => setEditing(null)} onDone={(m) => { setMsg(m); setEditing(null); load(); }} /> : (
                  <div className="flex items-start justify-between gap-2 border border-slate-200 rounded px-2.5 py-1.5">
                    <span className="whitespace-nowrap font-bold">{LEVELS[p.alert_level] || p.alert_level}</span>
                    <span className="text-right">
                      {(p.channels_json || []).map((c: string) => CHANNELS[c] || c).join(', ')} · {p.remind_interval_sec / 60}분마다 다시 알림
                      {p.alert_level === 'PRIORITY' && ` · ${p.escalate_after_sec / 60}분 뒤 ${ROLE_LABELS[p.escalation_target_role] || p.escalation_target_role}에게도`}
                      {' '}<button aria-label={`${LEVELS[p.alert_level]} 고치기`} onClick={() => setEditing(p.id)} className="text-sky-700 hover:underline">고치기</button>
                    </span>
                  </div>
                )}
              </div>
            ))}
          </div>
          <h3 className="text-xs font-bold text-slate-700 mb-1">지금 적용되는 설정</h3>
          <dl className="space-y-1 text-xs">{Object.entries(settings).map(([k, v]) => <div key={k} className="flex justify-between gap-2"><dt className="text-slate-600">{k}</dt><dd className="font-medium text-right">{String(v)}</dd></div>)}</dl>
        </div>
      </div>

      {isAdmin && <SiteForm onDone={(m) => { setMsg(m); load(); }} />}

      <AuditLog users={users} />
    </div>
  );
}
