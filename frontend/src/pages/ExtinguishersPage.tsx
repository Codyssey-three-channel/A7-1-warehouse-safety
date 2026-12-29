import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { apiFetch } from '../lib/api';
import { useLiveReload } from '../lib/live';
import { extinguisherModels, parseExtinguisherComparison } from '../lib/extinguisherComparison';

type Zone = { id: string; name: string; is_active: boolean };
type RegisteredObject = { id: string; label: string; model_class_name: string; expected_qty: number | null; is_active: boolean };
type ZoneObjects = { zone: Zone; objects: RegisteredObject[] | null };
type OpenEvent = { zone_id: string };

const sectionClass = 'rounded-xl border border-slate-200 bg-white p-4';
const tableClass = 'w-full text-left text-sm [&_td]:px-3 [&_td]:py-2 [&_th]:px-3 [&_th]:py-2';
const headerClass = 'bg-slate-50 text-xs text-slate-600';

function ExtinguisherStatus() {
  const [zones, setZones] = useState<ZoneObjects[] | null>(null);
  const [events, setEvents] = useState<OpenEvent[] | null>(null);
  const [loadFailed, setLoadFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const [revision, setRevision] = useState(0);

  useLiveReload(() => setRevision((current) => current + 1), ({ type }) => type.startsWith('event.'));

  useEffect(() => {
    let active = true;
    setLoading(true);
    const zonesRequest = apiFetch<Zone[]>('/zones').then((list) => Promise.all(
      list.filter((zone) => zone.is_active).map(async (zone) => {
        try {
          const detail = await apiFetch<{ objects: RegisteredObject[] }>(`/zones/${encodeURIComponent(zone.id)}`);
          return {
            zone,
            objects: detail.objects.filter((object) =>
              object.is_active && object.model_class_name.trim().toLowerCase() === 'fire_extinguisher'),
          };
        } catch {
          return { zone, objects: null };
        }
      }),
    ));
    void Promise.allSettled([zonesRequest, apiFetch<OpenEvent[]>('/events?tab=action_required')])
      .then(([zoneResult, eventResult]) => {
        if (!active) return;
        setZones(zoneResult.status === 'fulfilled' ? zoneResult.value : null);
        setEvents(eventResult.status === 'fulfilled' ? eventResult.value : null);
        setLoadFailed(zoneResult.status === 'rejected');
        setLoading(false);
      });
    return () => { active = false; };
  }, [revision]);

  // 필요한 GET /extinguishers/status 응답(제안): 활성 소화기 지정 위치마다
  // { zone_id, object_profile_id, position_id, label, position_status:
  //   'IN_PLACE' | 'MISSING' | 'UNKNOWN', last_inspected_at: ISO 8601 | null,
  //   has_unresolved_alert: boolean | null }.
  // 프로필 하나가 여러 대를 나타낼 수 있으므로 위치별 식별자가 필요하다.
  // 정상/관측 불가도 점검 결과에 포함한다. 이벤트 목록은 zone_id만 공개하며
  // 개별 소화기에 알림을 귀속하려면 위치 또는 물체 식별자가 필요하다.
  const alertCounts = new Map<string, number>();
  for (const event of events ?? []) {
    alertCounts.set(event.zone_id, (alertCounts.get(event.zone_id) ?? 0) + 1);
  }
  const visible = zones?.filter(({ objects }) => objects === null || objects.length > 0);

  return (
    <section className={sectionClass} aria-labelledby="extinguisher-status">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 id="extinguisher-status" className="text-base font-semibold">소화기 상태</h2>
        <button type="button" disabled={loading} onClick={() => setRevision((current) => current + 1)}
          className="rounded-md border border-slate-200 px-3 py-1 text-xs disabled:opacity-50">새로고침</button>
      </div>
      <p className="mb-3 text-xs text-slate-600">등록 프로필별로 표시합니다. 소화기별 위치 상태(제자리·이탈), 점검 시각 및 알림 연결은 현재 조회할 수 없습니다.</p>
      {loading && <p role="status" className="text-sm text-slate-500">조회 중…</p>}
      {!loading && loadFailed && <p role="alert" className="text-sm text-red-700">구역 목록을 불러오지 못했습니다.</p>}
      {!loading && visible?.length === 0 && <p className="text-sm text-slate-500">활성 구역에 등록된 소화기가 없습니다.</p>}
      {!!visible?.length && (
        <div className="overflow-x-auto">
          <table className={tableClass}>
            <thead className={headerClass}>
              <tr><th>구역</th><th>등록 소화기</th><th>지정 위치 상태</th><th>마지막 점검 시각</th><th>미처리 알림 (소화기)</th><th>미처리 알림 (구역 전체)</th></tr>
            </thead>
            {visible.map(({ zone, objects }) => {
              const count = alertCounts.get(zone.id) ?? 0;
              return (
                <tbody key={zone.id} className="divide-y divide-slate-100 border-t border-slate-200">
                  {(objects ?? [null]).map((object, index) => (
                    <tr key={object?.id ?? zone.id}>
                      {index === 0 && <th scope="rowgroup" rowSpan={objects?.length ?? 1}>
                        <Link className="text-sky-700 hover:underline" to={`/sectors/${encodeURIComponent(zone.id)}`}>{zone.name}</Link>
                      </th>}
                      <td>{object ? object.label : '등록 목록 조회 실패'}{object?.expected_qty != null && ` (기준 ${object.expected_qty}대)`}</td>
                      <td><span className="rounded bg-slate-100 px-2 py-1 text-xs text-slate-700">미확인</span></td>
                      <td>미확인</td>
                      <td>{events !== null && count === 0 && object ? '없음' : '미확인'}</td>
                      {index === 0 && <td rowSpan={objects?.length ?? 1}>
                        {events === null ? '미확인' : count ? <span className="font-semibold text-amber-800">있음 ({count}건)</span> : '없음'}
                      </td>}
                    </tr>
                  ))}
                </tbody>
              );
            })}
          </table>
        </div>
      )}
    </section>
  );
}

function ExtinguisherComparison() {
  const [result, setResult] = useState<ReturnType<typeof parseExtinguisherComparison> | null>(null);
  const [threshold, setThreshold] = useState(50);
  const [error, setError] = useState('');
  const readVersion = useRef(0);

  async function load(file?: File) {
    const version = ++readVersion.current;
    setResult(null);
    setError('');
    if (!file) return;
    try {
      const parsed = parseExtinguisherComparison(await file.text());
      const image = new Image();
      image.src = parsed.image;
      await image.decode();
      if (version === readVersion.current) setResult(parsed);
    } catch {
      if (version === readVersion.current) setError('결과 JSON을 읽을 수 없습니다. 사진 형식과 두 모델의 박스 및 신뢰도 값을 확인하세요.');
    }
  }

  return (
    <section className={sectionClass} aria-labelledby="extinguisher-comparison">
      <h2 id="extinguisher-comparison" className="mb-3 text-base font-semibold">소화기 탐지 비교</h2>
      <div className="mb-3 flex flex-wrap items-center gap-4 text-sm">
        <label className="flex flex-col gap-1 font-medium">
          결과 JSON
          <input type="file" accept=".json,application/json" onChange={(event) => {
            void load(event.currentTarget.files?.[0]);
            event.currentTarget.value = '';
          }} className="text-xs file:mr-2 file:rounded file:border-0 file:bg-slate-100 file:px-3 file:py-1.5" />
        </label>
        <label className="flex flex-col gap-1 font-medium">
          신뢰도 임계값 {threshold}%
          <input type="range" min={0} max={100} value={threshold}
            onChange={(event) => setThreshold(event.currentTarget.valueAsNumber)} className="accent-sky-600" />
        </label>
      </div>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {!result && !error && <p className="text-sm text-slate-500">같은 사진과 두 모델의 소화기 탐지 결과가 담긴 JSON을 선택하세요.</p>}
      {result && (
        <>
          {result.example && <p className="mb-2 text-sm font-semibold text-amber-800">예시 데이터</p>}
          <p className="mb-3 text-xs text-slate-600">
            {result.extinguisherAbsent ? '검토 결과, 사진에 소화기가 없습니다. 표시된 탐지는 모두 오탐 의심입니다.' : '결과 파일에 검토 표시가 있는 박스는 오탐 의심으로 표시합니다.'}
          </p>
          <div className="grid gap-4 md:grid-cols-2">
            {extinguisherModels.map((model) => {
              const detections = result.models[model].filter(({ confidence }) => confidence >= threshold / 100);
              const reviewed = detections.map((detection) => ({
                ...detection,
                suspected: result.extinguisherAbsent ? true : detection.falsePositiveSuspected,
              }));
              const suspectedCount = reviewed.filter(({ suspected }) => suspected === true).length;
              const unreviewedCount = reviewed.filter(({ suspected }) => suspected === undefined).length;
              return (
                <article key={model} aria-label={model} className="min-w-0 rounded-lg border border-slate-200 p-3">
                  <h3 className="text-sm font-semibold">{model}</h3>
                  <p className="my-2 text-xs text-slate-700">
                    {detections.length ? '탐지' : '미탐지'} · 탐지 수 {detections.length} · 오탐 의심 {suspectedCount}
                    {unreviewedCount > 0 && ` · 미검토 ${unreviewedCount}`}
                  </p>
                  <div className="relative overflow-hidden bg-slate-100">
                    <img src={result.image} alt={`${model} 비교 사진`} className="block h-auto w-full" />
                    {reviewed.map(({ box: [left, top, right, bottom], suspected }, index) => (
                      <div key={index} aria-hidden="true" className={`pointer-events-none absolute border-2 ${suspected ? 'border-dashed border-red-500' : 'border-sky-500'}`}
                        style={{ left: `${left * 100}%`, top: `${top * 100}%`, width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%` }}>
                        <span className={`absolute left-0 top-0 px-1 text-xs font-bold text-white ${suspected ? 'bg-red-700' : 'bg-sky-700'}`}>{index + 1}</span>
                      </div>
                    ))}
                  </div>
                  {reviewed.length > 0 && (
                    <table className={`${tableClass} mt-2`}>
                      <thead className={headerClass}><tr><th>박스</th><th>신뢰도</th><th>검토 결과</th></tr></thead>
                      <tbody className="divide-y divide-slate-100">
                        {reviewed.map(({ confidence, suspected }, index) => (
                          <tr key={index}>
                            <td>{index + 1}</td><td>{(confidence * 100).toFixed(1)}%</td>
                            <td className={suspected ? 'font-semibold text-red-700' : ''}>
                              {suspected === undefined ? '미검토' : suspected ? '오탐 의심' : '오탐 의심 없음'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </article>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

export default function ExtinguishersPage() {
  return (
    <div className="space-y-4 text-slate-800">
      <h1 className="text-xl font-bold">소화기 상태 및 탐지 비교</h1>
      <ExtinguisherStatus />
      <ExtinguisherComparison />
    </div>
  );
}
