import { ChangeEvent, FormEvent, MouseEvent, useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { apiFetch, formatKST } from '../lib/api';
import { AuthImage, StatusBadge } from '../components/Common';

export function SectorDetailPage() {
  const { zoneId } = useParams();
  const navigate = useNavigate();
  const [zones, setZones] = useState<any[]>([]);
  const [detail, setDetail] = useState<any | null>(null);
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

  async function saveMemo(objId: string) {
    try {
      const r = await apiFetch(`/objects/${objId}/memo`, {
        method: 'PATCH',
        body: JSON.stringify({ memo: memoDraft[objId] || '' }),
      });
      setMsg(`메모 즉시 저장 완료 (NOTIFY_ONLY · version 유지: v${r.version})`);
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

  async function requestMarginBump(ruleId: string, curMargin: number) {
    try {
      const r = await apiFetch(`/zones/${detail.zone.id}/rules/${ruleId}`, {
        method: 'PATCH',
        body: JSON.stringify({ safety_margin_cm: curMargin + 10, reason: '안전 마진 +10cm 상향 결재 상신' }),
      });
      setMsg(`결재 상신 완료 (${r.approval_request_id.slice(0, 8)}…) — 승인 전까지 기존 규칙 유지`);
      load();
    } catch (e: any) {
      setMsg(`오류: ${e.message}`);
    }
  }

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
            <Link to={`/zones/${detail.zone.id}/register`} className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-700">
              물체 등록 · 세그멘테이션
            </Link>
            <Link to={`/cameras/${detail.camera?.id}/calibration`} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              4점 보정 화면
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
                    Homography 보정됨 (오차 {detail.calibration.reprojection_error_cm}cm)
                  </span>
                ) : (
                  <span className="rounded bg-red-100 text-red-800 px-2 py-0.5 font-semibold">미보정 경고</span>
                )}
              </div>
            </div>
            <AuthImage assetId={detail.latest_overlay_asset_id} alt={detail.zone.name} />
            <p className="text-xs text-slate-600">{detail.zone.description}</p>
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
                  <div className="text-slate-600">유형: {r.rule_type} · 대상: {(r.target_classes_json || []).join(', ')}</div>
                  <div className="text-slate-600">마진: {r.safety_margin_cm}cm · 경계허용: {r.boundary_tolerance_cm}cm · 쿨다운: {r.cooldown_sec}초</div>
                  <div className="text-slate-600">자동종결: {r.allow_auto_resolve ? '주의만 허용' : '불가(결재 필수)'}{r.check_other_items ? ' · 다른 물건 확인' : ''}</div>
                  {r.unknown_classes?.length > 0 && <div className="font-semibold text-red-700">지금 모델은 {r.unknown_classes.join(', ')}을(를) 찾지 못합니다. 이 규칙은 점검 불가로 기록됩니다.</div>}
                  <button
                    onClick={() => requestMarginBump(r.id, r.safety_margin_cm)}
                    className="mt-1.5 rounded bg-slate-800 px-2 py-1 text-[11px] font-medium text-white hover:bg-slate-700"
                  >
                    마진 +10cm 변경 결재 상신
                  </button>
                </div>
              ))}
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-800 mb-2">담당자 · 운영 시간</h2>
              <div className="space-y-1 text-xs mb-3">
                {detail.assignments.map((a: any) => (
                  <div key={`${a.user_id}-${a.role}`} className="flex justify-between">
                    <span>{a.user_name}</span>
                    <StatusBadge status={a.role} />
                  </div>
                ))}
              </div>
              <div className="text-[11px] text-slate-500">
                {detail.zone.is_priority_safety
                  ? '안전 우선 구역: 24시간 상시 알림'
                  : '일반 3정5S 구역: 월~토 07:00~19:00 KST 알림 (비작업 시간 기록만)'}
              </div>
            </div>

            {!detail.zone.is_priority_safety && <PlannedUseCard key={detail.zone.id} zoneId={detail.zone.id} onMessage={setMsg} />}

            <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
              <h2 className="text-sm font-bold text-slate-800 mb-2">등록 물체 & 메모(NOTIFY_ONLY)</h2>
              {detail.objects.length === 0 ? (
                <div className="text-xs text-slate-400">등록된 물체 프로필이 없습니다.</div>
              ) : (
                detail.objects.map((o: any) => (
                  <div key={o.id} className="border-t border-slate-100 pt-2 mt-2 first:border-0 first:pt-0 first:mt-0 text-xs space-y-1">
                    <div className="font-bold">{o.label} <span className="font-normal text-slate-400">(v{o.version} · 최소 {o.expected_qty ?? '-'} · 최대 {o.max_qty ?? '-'}{o.is_hazardous ? ' · 위험물' : ''})</span></div>
                    <div className="flex gap-1.5">
                      <input
                        className="flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
                        placeholder="메모 수정(version 미증가)"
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

function PlannedUseCard({ zoneId, onMessage }: { zoneId: string; onMessage: (m: string) => void }) {
  const [uses, setUses] = useState<any[]>([]);
  const [form, setForm] = useState({ target: '', starts_at: '', ends_at: '' });

  async function load() {
    setUses(await apiFetch<any[]>(`/zones/${zoneId}/planned-uses`));
  }

  useEffect(() => {
    load();
  }, [zoneId]);

  async function add(e: FormEvent) {
    e.preventDefault();
    try {
      await apiFetch(`/zones/${zoneId}/planned-uses`, {
        method: 'POST',
        body: JSON.stringify({ target: form.target, starts_at: new Date(form.starts_at).toISOString(), ends_at: new Date(form.ends_at).toISOString() }),
      });
      setForm({ target: '', starts_at: '', ends_at: '' });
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

  const input = 'w-full rounded border border-slate-300 px-2 py-1 mt-0.5';
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm text-xs space-y-2">
      <h2 className="text-sm font-bold text-slate-800">사용 시간 미리 입력</h2>
      <p className="text-slate-500">이 시간에는 알리지 않고 점검 기록만 남깁니다.</p>
      {uses.map((u) => (
        <div key={u.id} className="flex items-center justify-between border-t border-slate-100 pt-1.5">
          <span>{u.target} · {formatKST(u.starts_at)} ~ {formatKST(u.ends_at)}</span>
          <button onClick={() => cancel(u.id)} className="text-red-600 hover:underline">취소</button>
        </div>
      ))}
      <form onSubmit={add} className="space-y-1.5">
        <label className="block">대상<input required className={input} value={form.target} onChange={(e) => setForm({ ...form, target: e.target.value })} placeholder="예: 대차 2대" /></label>
        <label className="block">시작<input required type="datetime-local" className={input} value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} /></label>
        <label className="block">종료<input required type="datetime-local" className={input} value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></label>
        <button className="w-full rounded bg-slate-800 py-1.5 font-semibold text-white">입력</button>
      </form>
    </div>
  );
}

export function CalibrationPage() {
  const { cameraId } = useParams();
  const [cams, setCams] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [pts, setPts] = useState<[number, number][]>([[400, 260], [800, 260], [860, 610], [340, 610]]);
  const [wCm, setWCm] = useState(200);
  const [hCm, setHCm] = useState(300);
  const [previewErr, setPreviewErr] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  async function load() {
    const cs = await apiFetch<any[]>('/cameras');
    setCams(cs);
    const cur = cs.find((c) => c.id === cameraId) || cs[0];
    setSelected(cur || null);
    if (cur?.calibration?.image_points_json?.length === 4) {
      setPts(cur.calibration.image_points_json);
    }
    if (cur?.calibration?.world_size_cm_json) {
      setWCm(cur.calibration.world_size_cm_json.width_cm || 200);
      setHCm(cur.calibration.world_size_cm_json.height_cm || 300);
    }
  }

  useEffect(() => {
    load();
  }, [cameraId]);

  function onSvgClick(e: MouseEvent<SVGSVGElement>) {
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * 1280);
    const y = Math.round(((e.clientY - rect.top) / rect.height) * 720);
    setPts((prev) => (prev.length >= 4 ? [[x, y]] : [...prev, [x, y]]));
  }

  async function previewOrSubmit(previewOnly: boolean) {
    if (!selected || pts.length !== 4) {
      setMsg('정확히 4개 꼭짓점을 클릭하세요.');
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
          : `4점 보정 결재 상신 완료 (${r.approval_request_id.slice(0, 8)}…) — 승인 후 운영 반영`,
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
      setMsg(`이미지 업로드 점검 완료 → 관측: ${r.observation_status} / 판정: ${r.verdict}`);
    } catch (err: any) {
      setMsg(`업로드 오류: ${err.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-slate-900">카메라 · 바닥 4점 Homography 보정 (SCR-04)</h1>
        <select
          value={selected?.id || ''}
          onChange={(e) => setSelected(cams.find((c) => c.id === e.target.value) || null)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
        >
          {cams.map((c) => (
            <option key={c.id} value={c.id}>{c.name} ({c.health?.status})</option>
          ))}
        </select>
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      {selected && (
        <div className="grid lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
            <div className="text-xs text-slate-500 mb-2">기준 이미지 위 바닥 사각형 4점을 시계방향(좌상→우상→우하→좌하)으로 클릭하세요.</div>
            <div className="relative rounded-lg overflow-hidden border border-slate-300">
              <AuthImage assetId={selected.ref_asset_id} alt={selected.name} className="w-full block" />
              <svg viewBox="0 0 1280 720" onClick={onSvgClick} className="absolute inset-0 w-full h-full cursor-crosshair">
                {pts.length >= 2 && (
                  <polygon points={pts.map((p) => p.join(',')).join(' ')} fill="rgba(56,189,248,0.22)" stroke="#0ea5e9" strokeWidth={4} />
                )}
                {pts.map((p, idx) => (
                  <g key={idx}>
                    <circle cx={p[0]} cy={p[1]} r={12} fill="#0284c7" stroke="#fff" strokeWidth={3} />
                    <text x={p[0] + 16} y={p[1] + 5} fill="#fff" fontSize={20} fontWeight="bold">P{idx + 1}</text>
                  </g>
                ))}
              </svg>
            </div>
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
              <h2 className="text-sm font-bold text-slate-800">수동 이미지 업로드 점검 (최대 20MB)</h2>
              <input type="file" accept="image/*" onChange={handleUpload} className="block w-full text-xs" />
              <div className="text-[11px] text-slate-500">
                최근 헬스: {selected.health?.status} · 마지막 성공: {formatKST(selected.health?.last_success_at)}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export function RegisterObjectPage() {
  const { zoneId } = useParams();
  const [zone, setZone] = useState<any | null>(null);
  const [mode, setMode] = useState<'manual' | 'segment' | 'dataset'>('segment');
  const [segPoly, setSegPoly] = useState<number[][] | null>(null);
  const [label, setLabel] = useState('');
  const [clsName, setClsName] = useState('cardboard_box');
  const [qty, setQty] = useState<string>('');
  const [dsSplit, setDsSplit] = useState<'train' | 'val' | 'test'>('train');
  const [isSyn, setIsSyn] = useState(true);
  const [maxQty, setMaxQty] = useState('');
  const [hazardous, setHazardous] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<any[]>('/zones').then((zs) => {
      const tid = zoneId && zoneId !== 'default' ? zoneId : zs[0]?.id;
      if (tid) apiFetch(`/zones/${tid}`).then(setZone);
    });
  }, [zoneId]);

  async function onClickSegment(e: MouseEvent<SVGSVGElement>) {
    if (mode !== 'segment') return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * 1280);
    const y = Math.round(((e.clientY - rect.top) / rect.height) * 720);
    const r = await apiFetch('/objects/segment-preview', {
      method: 'POST',
      body: JSON.stringify({ point_x: x, point_y: y, image_width: 1280, image_height: 720 }),
    });
    setSegPoly(r.polygon);
    setMsg(`(${r.model_id}) ${r.prompt_ko}`);
  }

  async function submitObject(e: FormEvent) {
    e.preventDefault();
    if (!zone) return;
    try {
      const r = await apiFetch(`/zones/${zone.zone.id}/objects`, {
        method: 'POST',
        body: JSON.stringify({
          label,
          model_class_name: clsName,
          expected_qty: qty ? Number(qty) : null,
          max_qty: maxQty ? Number(maxQty) : null,
          is_hazardous: hazardous,
          seg_mask_json: segPoly,
          registration_mode: segPoly ? 'SEGMENTED' : 'MANUAL',
          reason: 'SCR-05 물체 등록 결재 상신',
        }),
      });
      setMsg(`물체 등록 결재 상신 완료 (${r.approval_request_id.slice(0, 8)}…)`);
      setLabel('');
      setSegPoly(null);
    } catch (err: any) {
      setMsg(`오류: ${err.message}`);
    }
  }

  async function addSample() {
    try {
      const ds = await apiFetch('/custom-datasets', { method: 'POST', body: JSON.stringify({ name: `${clsName} 맞춤셋` }) });
      const s = await apiFetch(`/custom-datasets/${ds.id}/samples`, {
        method: 'POST',
        body: JSON.stringify({ split: dsSplit, is_synthetic: isSyn, annotation_json: { label: clsName } }),
      });
      setMsg(`샘플 적재 성공: split=${s.split}, is_synthetic=${s.is_synthetic}`);
    } catch (err: any) {
      setMsg(`차단됨: ${err.message}`);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold text-slate-900">물체 등록 · 클릭 세그멘테이션 · 다각도 촬영 (SCR-05)</h1>
        <div className="flex gap-1 bg-white border border-slate-200 rounded-lg p-1 text-xs">
          {([['manual', 'P0 수동 등록'], ['segment', 'P1 클릭 세그멘테이션'], ['dataset', 'P2 맞춤 데이터셋']] as const).map(([k, lbl]) => (
            <button key={k} onClick={() => setMode(k)} className={`px-3 py-1 rounded-md font-medium ${mode === k ? 'bg-sky-600 text-white' : 'text-slate-600'}`}>{lbl}</button>
          ))}
        </div>
      </div>

      {msg && <div className="rounded-lg bg-sky-50 border border-sky-200 px-3 py-2 text-xs text-sky-800">{msg}</div>}

      <div className="grid lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs text-slate-500 mb-2">
            {mode === 'segment' ? '기준 이미지 위 물체를 클릭하면 MobileSAM(Mock) 윤곽이 제안됩니다.' : '기준 이미지 미리보기'}
          </div>
          <div className="relative rounded-lg overflow-hidden border border-slate-300">
            <AuthImage assetId={zone?.latest_raw_asset_id} alt="기준 이미지" className="w-full block" />
            <svg viewBox="0 0 1280 720" onClick={onClickSegment} className="absolute inset-0 w-full h-full cursor-crosshair">
              {segPoly && (
                <polygon points={segPoly.map((p) => p.join(',')).join(' ')} fill="rgba(16,185,129,0.32)" stroke="#10b981" strokeWidth={4} />
              )}
            </svg>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          {mode !== 'dataset' ? (
            <form onSubmit={submitObject} className="space-y-3 text-xs">
              <h2 className="text-sm font-bold text-slate-800">물체 정보 (결재 승인 후 운영 반영)</h2>
              <label className="block">물체명<input required className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="예: 비상 소화기 A" /></label>
              <label className="block">모델 클래스
                <select className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={clsName} onChange={(e) => setClsName(e.target.value)}>
                  {['cardboard_box', 'wood_crate', 'fire_extinguisher', 'jerrycan', 'hand_cart', 'person'].map((c) => <option key={c} value={c}>{c}</option>)}
                </select>
              </label>
              <label className="block">최소 수량(선택)<input type="number" min={1} className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={qty} onChange={(e) => setQty(e.target.value)} /></label>
              <label className="block">최대 수량(선택)<input type="number" min={1} className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={maxQty} onChange={(e) => setMaxQty(e.target.value)} /></label>
              <label className="flex items-center gap-2"><input type="checkbox" checked={hazardous} onChange={(e) => setHazardous(e.target.checked)} />위험물</label>
              <p className="text-slate-500">쌓이거나 가려져 보이지 않는 물건은 세지 못합니다.</p>
              {segPoly && (
                <div className="rounded bg-emerald-50 border border-emerald-200 p-2 text-emerald-800">
                  "이게 맞나요?" 마스크 점 {segPoly.length}개 추출됨 ·{' '}
                  <button type="button" onClick={() => setSegPoly(null)} className="underline">수동으로 초기화</button>
                </div>
              )}
              <button className="w-full rounded-lg bg-sky-600 py-2 font-semibold text-white hover:bg-sky-700">OBJECT_CHANGE 결재 상신</button>
            </form>
          ) : (
            <div className="space-y-3 text-xs">
              <h2 className="text-sm font-bold text-slate-800">맞춤 데이터셋 분리 가드 (Q7)</h2>
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={isSyn} onChange={(e) => { setIsSyn(e.target.checked); if (e.target.checked && dsSplit === 'test') setDsSplit('train'); }} />
                합성 데이터(is_synthetic)
              </label>
              <label className="block">Split 선택
                <select className="w-full rounded border border-slate-300 px-2.5 py-1.5 mt-0.5" value={dsSplit} onChange={(e) => setDsSplit(e.target.value as any)}>
                  <option value="train">train (학습 전용)</option>
                  <option value="val">val (검증 전용)</option>
                  <option value="test" disabled={isSyn}>test (실촬영 전용 — 합성 금지)</option>
                </select>
              </label>
              <button onClick={addSample} className="w-full rounded-lg bg-slate-800 py-2 font-semibold text-white">샘플 적재 테스트</button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
