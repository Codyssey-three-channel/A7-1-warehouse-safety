// 리포트: 기간을 고르면 구역마다 시간의 흐름을 띠로 그리고, 정상률·정상 아닌 시간·사건 수를 보인다.
// 띠는 SVG로 직접 그린다. 다섯 묶음은 색과 함께 무늬로도 나눈다(색만으로 전하지 않는다).
"use strict";

(function () {
  const el = ZC.el;
  const svg = ZC.svg;
  const $ = (id) => document.getElementById(id);
  const HOUR = 3600 * 1000;
  const PRESETS = [
    ["all", "기록 전체"],
    ["1h", "최근 1시간"],
    ["8h", "최근 8시간"],
    ["24h", "최근 24시간"],
  ];
  const MAX_ALL_MS = 7 * 24 * HOUR; // '기록 전체'도 최근 7일까지만 본다

  let preset = "all";
  let report = null; // 마지막으로 받은 리포트
  let snaps = []; // 상태표의 시각들 (ISO)
  let busy = false;
  let lastFollowAt = 0;

  const groupLabel = (g) => ZC.label("group", g);

  // ---------------------------------------------------------------- 무늬 (한 번만 만든다)

  function buildPatterns() {
    const defs = svg("defs");
    const add = (group, fg) => {
      const p = svg("pattern", { id: "pat-" + group, patternUnits: "userSpaceOnUse", width: 8, height: 8 });
      p.append(svg("rect", { width: 8, height: 8, class: "pat-" + group + "-bg" }));
      if (fg) p.append(fg);
      defs.append(p);
    };
    add("normal", null); // 꽉 찬 색
    add("abnormal", svg("path", { d: "M-2,2 l4,-4 M0,8 l8,-8 M6,10 l4,-4", class: "pat-abnormal-fg" })); // 빗금
    add("unseen", svg("circle", { cx: 4, cy: 4, r: 1.6, class: "pat-unseen-fg" })); // 점
    add("no_photo", svg("path", { d: "M0,4 h8", class: "pat-no_photo-fg" })); // 가로줄
    add("no_record", svg("path", { d: "M4,0 v8", class: "pat-no_record-fg" })); // 세로줄
    const holder = svg("svg", { width: 0, height: 0, "aria-hidden": "true", style: "position: absolute" });
    holder.append(defs);
    document.body.prepend(holder);
  }

  function renderLegend() {
    const box = ZC.clear($("legend"));
    for (const g of ZC.GROUPS) {
      const sw = svg("svg", { class: "swatch", width: 34, height: 15, "aria-hidden": "true" });
      sw.append(svg("rect", { width: 34, height: 15, fill: "url(#pat-" + g + ")", stroke: "#8d96a2", "stroke-width": 1 }));
      box.append(el("span", null, sw, groupLabel(g)));
    }
    box.append(el("span", { class: "muted", text: "'정상 아님'은 물건 있음, 자리 비움, 선 걸침, 다른 물건, 수량 다름을 묶은 것입니다." }));
  }

  // ---------------------------------------------------------------- 기간

  function buildControls() {
    const box = $("presets");
    for (const [key, name] of PRESETS) {
      box.append(el("button", { type: "button", "data-preset": key, "aria-pressed": String(key === preset), onclick: () => choosePreset(key), text: name }));
    }
    box.append(el("button", { type: "button", "data-preset": "custom", "aria-pressed": "false", onclick: () => choosePreset("custom"), text: "직접 고르기" }));
    $("period-apply").addEventListener("click", () => {
      preset = "custom";
      $("period-follow").checked = false;
      markPreset();
      load();
    });
    $("period-zone").addEventListener("change", load);
    $("period-follow").addEventListener("change", () => {
      if ($("period-follow").checked && preset === "custom") preset = "24h";
      markPreset();
      if ($("period-follow").checked) choosePreset(preset);
    });
    $("snap-add").addEventListener("click", () => {
      const value = $("snap-at").value;
      if (!value) return;
      addSnap(value + ":00");
    });
    $("snap-clear").addEventListener("click", () => {
      snaps = [];
      load();
    });
  }

  function markPreset() {
    document.querySelectorAll("#presets button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.preset === preset)));
  }

  async function choosePreset(key) {
    preset = key;
    markPreset();
    if (key === "custom") {
      $("period-follow").checked = false;
      $("period-start").focus();
      return;
    }
    $("period-follow").checked = true;
    await setRange();
    load();
  }

  // 고른 갈래대로 시작과 끝 입력을 채운다.
  async function setRange() {
    const now = ZC.now();
    let start;
    if (preset === "all") {
      start = await firstRecord(now);
      if (!start || now - start > MAX_ALL_MS) start = new Date(now.getTime() - (start ? MAX_ALL_MS : 24 * HOUR));
    } else {
      start = new Date(now.getTime() - { "1h": 1, "8h": 8, "24h": 24 }[preset] * HOUR);
    }
    $("period-start").value = ZC.toInput(start);
    $("period-end").value = ZC.toInput(now);
  }

  // 가장 이른 기록의 시각(분 단위로 내림). 없으면 null
  async function firstRecord(now) {
    try {
      const data = await ZC.api("/api/observations", { params: { start: "2000-01-01T00:00:00", end: ZC.toIso(new Date(now.getTime() + 1000)), order: "asc", limit: 1 } });
      const first = data.observations[0];
      if (!first) return null;
      const d = ZC.parseTime(first.captured_at);
      d.setSeconds(0, 0);
      return d;
    } catch (error) {
      return null;
    }
  }

  function renderZoneFilter(state) {
    const select = $("period-zone");
    const model = JSON.stringify(state.zones.map((z) => [z.id, z.name]));
    if (select.__zcKey === model) return;
    select.__zcKey = model;
    const keep = select.value;
    while (select.options.length > 1) select.remove(1);
    for (const z of state.zones) select.append(el("option", { value: z.id, text: z.name }));
    select.value = state.zones.some((z) => z.id === keep) ? keep : "";
  }

  // ---------------------------------------------------------------- 읽기

  async function load() {
    if (busy) return;
    const startText = $("period-start").value;
    const follow = $("period-follow").checked;
    // 따라가는 중이면 끝은 지금(초까지). 아니면 입력한 분
    const endText = follow && ZC.state ? ZC.state.now.slice(0, 19) : $("period-end").value ? $("period-end").value + ":00" : "";
    if (!startText || !endText) return;
    busy = true;
    try {
      report = await ZC.api("/api/report", { params: { start: startText + ":00", end: endText, zone_id: $("period-zone").value, at: snaps } });
      ZC.clear($("period-message"));
      render();
    } catch (error) {
      ZC.clear($("period-message")).append(el("div", { class: "error-box", text: error.message }));
    } finally {
      busy = false;
    }
  }

  // ---------------------------------------------------------------- 그리기

  const ms = (iso) => ZC.parseTime(iso).getTime();

  function excludedText(basis) {
    const ex = basis.excluded_seconds;
    const parts = ["unseen", "no_photo", "no_record"].filter((k) => ex[k] > 0).map((k) => groupLabel(k) + " " + ZC.fmtDuration(ex[k]));
    return parts.length ? "분모에서 뺀 시간: " + parts.join(" · ") : "분모에서 뺀 시간 없음";
  }

  const fmtSpan = (s) => (s > 0 ? ZC.fmtDuration(s) : "없음");

  function rateStat(rate, basis, prefix) {
    const value = rate === null ? "셀 수 없음" : ZC.fmtPercent(rate);
    const detail =
      rate === null
        ? "판정할 수 있었던 시간이 없습니다. " + excludedText(basis)
        : (prefix || "") + "판정할 수 있었던 " + ZC.fmtDuration(basis.judged_seconds) + " 가운데 정상 " + ZC.fmtDuration(basis.normal_seconds) + ". " + excludedText(basis);
    return stat("정상률", value, detail);
  }

  function stat(key, value, detail, extra) {
    return el("div", { class: "stat" }, el("div", { class: "k", text: key }), el("div", { class: "v", text: value }), detail ? el("div", { class: "d", text: detail }) : null, extra || null);
  }

  function eventsText(ev) {
    const parts = [["needs_check", "확인 필요"], ["resolved", "해소"], ["brief", "잠깐"], ["watching", "지켜보는 중"]]
      .filter(([k]) => ev[k])
      .map(([k, name]) => name + " " + ev[k]);
    if (ev.notified) parts.push("알린 것 " + ev.notified);
    return parts.join(" · ") || "없음";
  }

  function abnormalText(byValue) {
    const parts = Object.entries(byValue)
      .filter(([k, s]) => s > 0 && ZC.groupOf(k) === "abnormal")
      .map(([k, s]) => ZC.label("value", k) + " " + ZC.fmtDuration(s));
    return parts.join(" · ") || "없음";
  }

  function photosText(photos, reasons) {
    if (!photos.total) return "이 기간에 들어온 사진이 없습니다.";
    let text = "볼 수 없음 " + photos.unseen + "장 (" + ZC.fmtPercent(photos.unseen / photos.total) + ")";
    const r = Object.entries(reasons || {}).map(([k, n]) => (k === "unknown" ? "이유 없음" : ZC.label("reason", k)) + " " + n);
    if (r.length) text += " · " + r.join(", ");
    return text;
  }

  function render() {
    const r = report;
    const clipped = r.end !== r.requested_end;
    const t = r.totals;
    const totals = ZC.clear($("totals"));
    totals.append(
      el("p", { class: "muted", text: ZC.fmtFull(r.start) + " – " + ZC.fmtFull(r.end) + " (" + ZC.fmtDuration(r.period_seconds) + ")" + (clipped ? " · 아직 오지 않은 시간은 세지 않았습니다." : "") }),
      el(
        "div",
        { class: "stats" },
        rateStat(t.normal_rate, t.normal_rate_basis, "구역 " + t.zones + "곳의 시간을 더해 "),
        stat("정상이 아니었던 시간", fmtSpan(t.abnormal_seconds), "구역 " + t.zones + "곳의 합. 볼 수 없음과 사진 없음은 들지 않습니다."),
        stat("사건", (t.events.total || 0) + "건", eventsText(t.events)),
        stat("들어온 사진", t.photos.total + "장", t.photos.total ? "볼 수 없음 " + t.photos.unseen + "장 (" + ZC.fmtPercent(t.unseen_photo_ratio) + ")" : "이 기간에 들어온 사진이 없습니다.")
      )
    );

    const box = ZC.clear($("zones"));
    if (!r.zones.length) {
      box.append(el("div", { class: "empty" }, "등록한 구역이 없습니다. ", el("a", { href: "zones.html", text: "구역 그리러 가기" })));
    }
    for (const z of r.zones) {
      const band = el("div", { class: "band-wrap" });
      const longest = z.longest_event;
      box.append(
        el(
          "div",
          { class: "zone-report" },
          el("h3", null, z.zone_name, el("span", { class: "tag", text: ZC.label("zone_kind", z.kind) }), z.importance === "high" ? el("span", { class: "tag high", text: ZC.label("importance", z.importance) }) : null),
          band,
          el(
            "div",
            { class: "stats" },
            rateStat(z.normal_rate, z.normal_rate_basis),
            stat("정상이 아니었던 시간", fmtSpan(z.abnormal_seconds), abnormalText(z.seconds_by_value)),
            stat("사건", z.events.total + "건", eventsText(z.events),
              longest ? el("div", { class: "d" }, "가장 긴 것: ", el("a", { href: ZC.eventHref(longest.id), text: longest.value_label + " " + ZC.fmtDuration(longest.seconds) + (longest.open ? " (열려 있음)" : "") })) : null),
            stat("들어온 사진", z.photos.total + "장", photosText(z.photos, z.unseen_by_reason))
          )
        )
      );
      drawBand(band, z, r);
    }
    renderSnapshots();
  }

  // 눈금 간격: 띠 너비에 눈금이 너무 빽빽하지 않은 가장 짧은 간격
  const STEPS = [1, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440].map((m) => m * 60 * 1000);
  function ticks(start, end, width) {
    const span = end - start;
    const step = STEPS.find((s) => span / s <= Math.max(2, width / 80)) || STEPS[STEPS.length - 1];
    const out = [];
    const first = new Date(start);
    first.setSeconds(0, 0);
    // 현장 시각으로 간격에 맞춘다 (자정 기준)
    const midnight = new Date(first);
    midnight.setHours(0, 0, 0, 0);
    let t = midnight.getTime() + Math.ceil((first.getTime() - midnight.getTime()) / step) * step;
    for (; t <= end; t += step) if (t >= start) out.push(t);
    return out;
  }

  function drawBand(holder, zone, r) {
    const start = ms(r.start);
    const end = ms(r.end);
    const draw = () => {
      const width = holder.clientWidth;
      if (!width) return;
      ZC.clear(holder);
      const height = 52;
      const barH = 30;
      const x = (t) => ((t - start) / Math.max(1, end - start)) * width;
      const box = svg("svg", { class: "band", width: width, height: height, style: "height: " + height + "px", role: "img", "aria-label": zone.zone_name + "의 시간 흐름" });
      for (const seg of zone.timeline) {
        const x0 = x(ms(seg.start));
        const x1 = x(ms(seg.end));
        const text = seg.label + " · " + ZC.fmtTime(seg.start) + "–" + ZC.fmtTime(seg.end) + " (" + ZC.fmtDuration(seg.seconds) + ")" + (seg.photos ? " · 사진 " + seg.photos + "장" : "");
        const rect = svg("rect", {
          class: "seg",
          x: x0.toFixed(1),
          y: 0,
          width: Math.max(1, x1 - x0).toFixed(1),
          height: barH,
          fill: "url(#pat-" + seg.group + ")",
          tabindex: "0",
          "aria-label": text,
        });
        rect.addEventListener("mousemove", (event) => tip(text + "\n누르면 이 시각을 상태표에 더합니다", event.clientX, event.clientY));
        rect.addEventListener("mouseleave", hideTip);
        rect.addEventListener("focus", () => {
          const b = rect.getBoundingClientRect();
          tip(text, b.left + b.width / 2, b.bottom);
        });
        rect.addEventListener("blur", hideTip);
        box.append(rect);
      }
      box.append(svg("line", { class: "axis", x1: 0, x2: width, y1: barH + 0.5, y2: barH + 0.5 }));
      for (const t of ticks(start, end, width)) {
        const tx = x(t);
        box.append(svg("line", { class: "axis", x1: tx, x2: tx, y1: barH, y2: barH + 5 }));
        const anchor = tx < 20 ? "start" : tx > width - 20 ? "end" : "middle";
        box.append(svg("text", { class: "tick", x: tx, y: barH + 17, "text-anchor": anchor, text: ZC.fmtTime(ZC.toIso(new Date(t))) }));
      }
      for (const iso of snaps) {
        const t = ms(iso);
        if (t < start || t > end) continue;
        box.append(svg("line", { x1: x(t), x2: x(t), y1: -2, y2: barH + 2, stroke: "#17202b", "stroke-width": 2, "stroke-dasharray": "3 2" }));
      }
      box.addEventListener("click", (event) => {
        const b = box.getBoundingClientRect();
        const t = new Date(start + ((event.clientX - b.left) / width) * (end - start));
        t.setSeconds(0, 0);
        addSnap(ZC.toIso(t));
      });
      holder.append(box);
    };
    holder.__draw = draw;
    draw();
  }

  // ---------------------------------------------------------------- 풍선 도움말

  let tipBox = null;
  function tip(text, cx, cy) {
    if (!tipBox) {
      tipBox = el("div", { id: "zc-tip", role: "tooltip", style: "white-space: pre-line" });
      document.body.append(tipBox);
    }
    tipBox.textContent = text;
    tipBox.classList.remove("hidden");
    const w = tipBox.offsetWidth;
    tipBox.style.left = Math.min(window.innerWidth - w - 8, Math.max(8, cx + 12)) + "px";
    tipBox.style.top = cy + 16 + "px";
  }
  function hideTip() {
    if (tipBox) tipBox.classList.add("hidden");
  }

  // ---------------------------------------------------------------- 상태표

  function addSnap(iso) {
    if (!snaps.includes(iso)) snaps.push(iso);
    snaps.sort();
    if (snaps.length > 8) snaps = snaps.slice(-8);
    load();
  }

  function renderSnapshots() {
    const box = ZC.clear($("snapshots"));
    const list = report.snapshots || [];
    if (!list.length) {
      box.append(el("div", { class: "muted", text: "더한 시각이 없습니다." }));
      return;
    }
    const head = el("tr", null, el("th", { text: "구역" }));
    for (const s of list) {
      const remove = el("button", { type: "button", class: "small", "aria-label": ZC.fmtFull(s.at) + " 빼기", text: "빼기" });
      remove.addEventListener("click", () => {
        snaps = snaps.filter((a) => ZC.parseTime(a).getTime() !== ZC.parseTime(s.at).getTime());
        load();
      });
      head.append(el("th", null, ZC.fmtFull(s.at), " ", remove, s.in_period ? null : el("div", { class: "hint", text: "고른 기간 밖" })));
    }
    const body = el("tbody");
    const zones = list[0].zones;
    zones.forEach((z, i) => {
      const row = el("tr", null, el("td", null, el("strong", { text: z.zone_name })));
      for (const s of list) {
        const cell = s.zones[i];
        row.append(el("td", null, s.in_period ? el("span", { class: "value g-" + cell.group }, ZC.mark(cell.group), cell.label) : el("span", { class: "muted", text: "–" })));
      }
      body.append(row);
    });
    box.append(el("div", { style: "overflow-x: auto" }, el("table", null, el("thead", null, head), body)));
  }

  // ---------------------------------------------------------------- 시작

  buildPatterns();
  buildControls();
  let started = false;
  window.addEventListener("resize", () => document.querySelectorAll(".band-wrap").forEach((b) => b.__draw && b.__draw()));
  ZC.init("report", async (state) => {
    renderZoneFilter(state);
    if (!started) {
      started = true;
      renderLegend();
      await setRange();
      load();
      return;
    }
    // 끝을 지금에 맞추는 중이면 새로 읽는다 (너무 잦지 않게)
    if ($("period-follow").checked && Date.now() - lastFollowAt > 4000) {
      lastFollowAt = Date.now();
      if (preset !== "all" && preset !== "custom") await setRange(); // 최근 n시간이면 시작도 함께 옮긴다
      else $("period-end").value = ZC.toInput(ZC.now());
      load();
    }
  });
})();
