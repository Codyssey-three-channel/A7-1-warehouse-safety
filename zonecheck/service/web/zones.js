// 구역 등록: 사진 위를 눌러 구역 선을 그리고, 이름·종류·주기를 적어 등록한다. 기준 사진도 이 쪽에서 관리한다.
"use strict";

(function () {
  const el = ZC.el;
  const $ = (id) => document.getElementById(id);
  const photo = new ZC.PhotoView($("photo"));
  const svg = photo.svg;

  // 그리는 중인 구역. editing은 고치는 구역의 id(새 구역이면 null)
  const draft = { active: false, editing: null, points: [], closed: false };
  let drag = null; // 끌고 있는 점 {index, moved, x, y}
  let zones = [];
  let base = null; // 바탕 사진 {url, w, h, kind}
  let formBuilt = false;

  const minutes = (seconds) => String(Math.round((seconds / 60) * 100) / 100);

  // ---------------------------------------------------------------- 바탕 사진과 구역 선

  function pickBase(state) {
    const loop = state.loop;
    if (loop.baseline && loop.baseline.ok && loop.baseline.width) {
      return { kind: "baseline", url: "/api/baseline/image?w=1600&v=" + loop.baseline.id, w: loop.baseline.width, h: loop.baseline.height };
    }
    if (loop.latest_photo) {
      const p = loop.latest_photo;
      return { kind: "latest", url: "/api/photos/latest?w=1600&t=" + encodeURIComponent(p.captured_at), w: p.width, h: p.height };
    }
    return null;
  }

  function renderBase(state) {
    const next = pickBase(state);
    // 그리는 동안에는 바탕이 된 최근 사진을 바꾸지 않는다
    if (draft.active && base && next && base.kind === "latest" && next.kind === "latest") return;
    if (next && base && next.url === base.url) return;
    base = next;
    const caption = ZC.clear($("caption"));
    if (!base) {
      photo.setPlaceholder("아직 사진이 없습니다. 사진이 들어오거나 아래에서 기준 사진을 올리면 구역을 그릴 수 있습니다.");
      return;
    }
    photo.setImage(base.url, base.w, base.h, base.kind === "baseline" ? "기준 사진" : "가장 최근 사진");
    caption.append(el("span", { text: base.kind === "baseline" ? "기준 사진 위에 그립니다." : "기준 사진이 아직 없어 가장 최근 사진 위에 그립니다." }));
  }

  photo.draw = function (target, scale) {
    for (const zone of zones) {
      if (draft.active && draft.editing === zone.id) continue;
      ZC.drawZone(target, zone.polygon, scale, { cls: "g-no_record", extra: "other", label: zone.name });
    }
    if (!draft.active || !draft.points.length) return;
    const pts = ZC.scaledPoints(draft.points, scale);
    const shape = draft.closed ? "polygon" : "polyline";
    target.append(ZC.svg(shape, { points: pts, class: "draft-shadow" }), ZC.svg(shape, { points: pts, class: draft.closed ? "draft-fill" : "draft-line" }));
    draft.points.forEach((p, i) => {
      const first = i === 0 && !draft.closed;
      const point = ZC.svg("circle", { cx: p[0] * scale, cy: p[1] * scale, r: first ? 10 : 8, class: "draft-point" + (first ? " first" : ""), "data-index": i });
      point.append(ZC.svg("title", { text: first && draft.points.length >= 3 ? "누르면 선이 닫힙니다" : "끌어서 옮깁니다" }));
      target.append(point);
    });
  };

  svg.addEventListener("pointerdown", (event) => {
    if (!draft.active || event.button !== 0) return;
    event.preventDefault();
    const index = event.target.getAttribute && event.target.getAttribute("data-index");
    if (index !== null && index !== undefined) {
      drag = { index: Number(index), moved: false, x: event.clientX, y: event.clientY };
      try {
        svg.setPointerCapture(event.pointerId);
      } catch (error) {
        // 잡지 못해도 그림판 안에서는 끌 수 있다
      }
      return;
    }
    if (draft.closed) return;
    const p = photo.toNatural(event);
    if (!p) return;
    draft.points.push(p);
    changed();
  });
  svg.addEventListener("pointermove", (event) => {
    if (!drag) return;
    if (!drag.moved && Math.hypot(event.clientX - drag.x, event.clientY - drag.y) < 4) return;
    drag.moved = true;
    const p = photo.toNatural(event);
    if (!p) return;
    draft.points[drag.index] = p;
    photo.redraw();
  });
  function endDrag(event) {
    if (!drag) return;
    const done = drag;
    drag = null;
    try {
      svg.releasePointerCapture(event.pointerId);
    } catch (error) {
      // 잡은 적이 없으면 그냥 넘어간다
    }
    // 처음 찍은 점을 (끌지 않고) 누르면 선이 닫힌다
    if (!done.moved && done.index === 0 && !draft.closed && draft.points.length >= 3) draft.closed = true;
    changed();
  }
  svg.addEventListener("pointerup", endDrag);
  svg.addEventListener("pointercancel", endDrag);

  function changed() {
    const locked = ZC.locked();
    photo.root.classList.toggle("drawing", draft.active);
    $("draw-new").disabled = locked || draft.active || !base;
    $("draw-undo").disabled = !draft.active || !draft.points.length;
    $("draw-close").disabled = !draft.active || draft.closed || draft.points.length < 3;
    $("draw-clear").disabled = !draft.active || !draft.points.length;
    let status = "";
    if (draft.active) {
      if (draft.closed) status = "선이 닫혔습니다 (점 " + draft.points.length + "개). 점을 끌어 다듬을 수 있습니다.";
      else if (!draft.points.length) status = "사진에서 구역의 첫 모서리를 눌러 주세요.";
      else if (draft.points.length < 3) status = "점 " + draft.points.length + "개. 모서리를 차례로 더 눌러 주세요.";
      else status = "점 " + draft.points.length + "개. 처음 찍은 점을 누르거나 '선 닫기'를 누르면 닫힙니다.";
    } else if (!base) status = "사진이 있어야 그릴 수 있습니다.";
    $("draw-status").textContent = status;
    $("form-panel").classList.toggle("hidden", !draft.active);
    photo.redraw();
  }

  $("draw-new").addEventListener("click", () => startDraft(null));
  $("draw-undo").addEventListener("click", () => {
    if (draft.closed) draft.closed = false;
    else draft.points.pop();
    changed();
  });
  $("draw-close").addEventListener("click", () => {
    draft.closed = true;
    changed();
  });
  $("draw-clear").addEventListener("click", () => {
    draft.points = [];
    draft.closed = false;
    changed();
  });

  // ---------------------------------------------------------------- 사진 크기

  // 좁은 칸을 정확히 그리도록 사진을 키운다. 화면 1화소가 원본 몇 화소인지가 줄어든다
  const ZOOMS = [1, 1.5, 2, 3, 4];
  let zoom = 0;
  function setZoom(index) {
    const box = $("photo-scroll");
    // 키우기 전에 보던 가운데를 키운 뒤에도 가운데에 둔다
    const cx = (box.scrollLeft + box.clientWidth / 2) / Math.max(1, box.scrollWidth);
    const cy = (box.scrollTop + box.clientHeight / 2) / Math.max(1, box.scrollHeight);
    zoom = Math.max(0, Math.min(ZOOMS.length - 1, index));
    $("photo").style.width = ZOOMS[zoom] * 100 + "%";
    $("zoom-level").textContent = ZOOMS[zoom] + "배";
    $("zoom-out").disabled = zoom === 0;
    $("zoom-in").disabled = zoom === ZOOMS.length - 1;
    box.scrollLeft = cx * box.scrollWidth - box.clientWidth / 2;
    box.scrollTop = cy * box.scrollHeight - box.clientHeight / 2;
    photo.redraw();
  }
  $("zoom-in").addEventListener("click", () => setZoom(zoom + 1));
  $("zoom-out").addEventListener("click", () => setZoom(zoom - 1));
  setZoom(0);

  // ---------------------------------------------------------------- 등록 양식

  function buildForm() {
    if (formBuilt || !ZC.meta) return;
    formBuilt = true;
    const radios = (box, name, labels) => {
      for (const [value, label] of Object.entries(labels)) {
        box.append(el("label", null, el("input", { type: "radio", name: name, value: value, onchange: updateHints }), " " + label));
      }
    };
    radios($("zone-kind"), "kind", ZC.meta.labels.zone_kind);
    radios($("zone-importance"), "importance", ZC.meta.labels.importance);
  }

  const chosen = (name) => {
    const input = document.querySelector('#zone-form input[name="' + name + '"]:checked');
    return input ? input.value : null;
  };
  const choose = (name, value) => {
    document.querySelectorAll('#zone-form input[name="' + name + '"]').forEach((input) => (input.checked = input.value === value));
  };

  function updateHints() {
    const kind = chosen("kind");
    const importance = chosen("importance") || "normal";
    $("home-fields").classList.toggle("hidden", kind !== "home");
    $("kind-hint").textContent =
      kind === "keep_clear" ? "통로나 비상구 앞처럼 물건이 놓이면 안 되는 곳입니다." : kind === "home" ? "소화기나 운반대처럼 물건이 늘 제자리에 있어야 하는 곳입니다." : "";
    const defaults = kind && ZC.meta ? ZC.meta.zone_defaults.find((d) => d.kind === kind && d.importance === importance) : null;
    if (defaults) {
      $("zone-interval").placeholder = minutes(defaults.check_interval_s);
      $("zone-grace").placeholder = minutes(defaults.grace_s);
      $("interval-hint").textContent = "비워 두면 초기값(" + ZC.fmtDuration(defaults.check_interval_s) + "마다)이 들어갑니다.";
      $("grace-hint").textContent =
        "비워 두면 초기값(" + (defaults.grace_s ? ZC.fmtDuration(defaults.grace_s) : "0분: 사진 두 장에 이어서 보이면 바로 알림") + ")이 들어갑니다.";
    } else {
      $("zone-interval").placeholder = $("zone-grace").placeholder = "";
      $("interval-hint").textContent = $("grace-hint").textContent = "종류를 고르면 초기값을 보여 줍니다.";
    }
  }

  function startDraft(zone) {
    buildForm();
    draft.active = true;
    draft.editing = zone ? zone.id : null;
    draft.points = zone ? zone.polygon.map((p) => [p[0], p[1]]) : [];
    draft.closed = !!zone;
    $("zone-form").reset();
    ZC.clear($("form-error"));
    ZC.clear($("zone-message"));
    $("form-title").textContent = zone ? "구역 고치기: " + zone.name : "새 구역";
    $("form-save").textContent = zone ? "고친 내용 저장" : "등록";
    if (zone) {
      $("zone-name").value = zone.name;
      choose("kind", zone.kind);
      choose("importance", zone.importance);
      $("zone-interval").value = minutes(zone.check_interval_s);
      $("zone-grace").value = minutes(zone.grace_s);
      choose("occupied", zone.baseline_occupied ? "yes" : "no");
      if (zone.expected) {
        $("expected-item").value = zone.expected.item;
        $("expected-min").value = zone.expected.min_count === null ? "" : zone.expected.min_count;
        $("expected-max").value = zone.expected.max_count === null ? "" : zone.expected.max_count;
      }
    } else {
      choose("importance", "normal");
    }
    updateHints();
    changed();
    renderZoneList();
    if (zone) photo.root.scrollIntoView({ block: "nearest" });
  }

  function stopDraft() {
    draft.active = false;
    draft.editing = null;
    draft.points = [];
    draft.closed = false;
    changed();
    renderZoneList();
  }
  $("form-cancel").addEventListener("click", stopDraft);

  function formError(text) {
    ZC.clear($("form-error")).append(el("div", { class: "error-box", role: "alert", text: text }));
  }

  // 양식을 읽어 서버에 보낼 내용을 만든다. 빠진 것이 있으면 이유를 적은 Error를 던진다.
  function readForm() {
    const number = (id, what, allowZero) => {
      const raw = $(id).value.trim();
      if (raw === "") return null; // 비우면 초기값
      const value = Number(raw);
      if (!isFinite(value) || value < 0 || (!allowZero && value === 0)) throw new Error(what + "는 " + (allowZero ? "0 이상의" : "0보다 큰") + " 숫자(분)로 적어 주세요.");
      return Math.round(value * 60 * 1000) / 1000;
    };
    const count = (id, what) => {
      const raw = $(id).value.trim();
      if (raw === "") return null;
      const value = Number(raw);
      if (!Number.isInteger(value) || value < 0) throw new Error(what + "은 0 이상의 정수로 적어 주세요.");
      return value;
    };
    if (!draft.closed) throw new Error(draft.points.length < 3 ? "사진에서 구역의 모서리를 세 곳 이상 눌러 구역 선을 그려 주세요." : "구역 선을 닫아 주세요. 처음 찍은 점을 누르거나 '선 닫기'를 누릅니다.");
    const kind = chosen("kind");
    if (!kind) throw new Error("종류를 골라 주세요.");
    const payload = {
      name: $("zone-name").value,
      kind: kind,
      importance: chosen("importance") || "normal",
      polygon: draft.points,
      check_interval_s: number("zone-interval", "점검 주기", false),
      grace_s: number("zone-grace", "허용 시간", true),
      baseline_occupied: false,
      expected: null,
    };
    if (kind === "home") {
      const occupied = chosen("occupied");
      if (!occupied) throw new Error("기준 사진에서 이 자리에 물건이 놓여 있는지 골라 주세요.");
      payload.baseline_occupied = occupied === "yes";
      const item = $("expected-item").value.trim();
      const low = count("expected-min", "최소 수량");
      const high = count("expected-max", "최대 수량");
      if (!item && (low !== null || high !== null)) throw new Error("있어야 할 것의 종류를 적어 주세요.");
      if (item) payload.expected = { item: item, min_count: low, max_count: high };
    }
    return payload;
  }

  $("zone-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    ZC.clear($("form-error"));
    let payload;
    try {
      payload = readForm();
    } catch (error) {
      return formError(error.message);
    }
    const editing = draft.editing;
    $("form-save").disabled = true;
    try {
      const saved = editing
        ? await ZC.api("/api/zones/" + encodeURIComponent(editing), { method: "PUT", body: payload })
        : await ZC.api("/api/zones", { body: payload });
      stopDraft();
      zoneMessage("'" + saved.name + "' 구역을 " + (editing ? "고쳤습니다." : "등록했습니다.") + " 점검 주기 " + ZC.fmtDuration(saved.check_interval_s) + ", 허용 시간 " + ZC.fmtGrace(saved.grace_s) + ".", "ok-box");
      await ZC.refresh();
    } catch (error) {
      formError(error.message); // 서버가 준 이유를 그대로 보인다
    } finally {
      $("form-save").disabled = false;
    }
  });

  // ---------------------------------------------------------------- 등록한 구역의 목록

  function zoneMessage(text, cls) {
    ZC.clear($("zone-message")).append(el("div", { class: cls, role: "status", text: text }));
  }

  async function removeZone(zone) {
    const open = zone.open_events.length;
    const ask =
      "'" + zone.name + "' 구역을 지울까요?\n" +
      (open ? "이 구역에 열려 있는 사건 " + open + "건이 닫힙니다.\n" : "이 구역에 열려 있는 사건이 있으면 함께 닫힙니다.\n") +
      "지난 기록과 증거 사진은 남습니다.";
    if (!confirm(ask)) return;
    try {
      const res = await ZC.api("/api/zones/" + encodeURIComponent(zone.id), { method: "DELETE" });
      if (draft.editing === zone.id) stopDraft();
      zoneMessage("'" + zone.name + "' 구역을 지웠습니다." + (res.closed_events.length ? " 열려 있던 사건 " + res.closed_events.length + "건을 닫았습니다." : ""), "ok-box");
    } catch (error) {
      zoneMessage(error.message, "error-box");
    }
    await ZC.refresh();
  }

  function renderZoneList() {
    const locked = ZC.locked();
    const model = [zones.map((z) => [z.id, z.name, z.kind, z.importance, z.check_interval_s, z.grace_s, z.expected, z.baseline_occupied, z.open_events.length]), locked, draft.editing];
    ZC.renderIfChanged($("zone-list"), model, (node) => {
      if (!zones.length) {
        node.append(el("div", { class: "empty", text: "아직 등록한 구역이 없습니다." }));
        return;
      }
      const body = el("tbody");
      for (const z of zones) {
        const details = [z.kind_label, z.importance_label, ZC.fmtDuration(z.check_interval_s) + "마다", "허용 시간 " + ZC.fmtGrace(z.grace_s)];
        if (z.kind === "home") details.push(z.baseline_occupied ? "기준 사진에 물건 있음" : "기준 사진에 비어 있음");
        if (z.expected) {
          const e = z.expected;
          const range = e.min_count === null && e.max_count === null ? "" : " " + (e.min_count === null ? "" : e.min_count) + "–" + (e.max_count === null ? "" : e.max_count) + "개";
          details.push("있어야 할 것: " + e.item + range);
        }
        body.append(
          el(
            "tr",
            { class: draft.editing === z.id ? "selected" : null },
            el("td", null, el("strong", { text: z.name }), el("div", { class: "muted", text: details.join(" · ") })),
            el(
              "td",
              { class: "nowrap" },
              el("button", { class: "small", type: "button", disabled: locked, onclick: () => startDraft(z), text: "고치기" }),
              " ",
              el("button", { class: "small danger", type: "button", disabled: locked, onclick: () => removeZone(z), text: "지우기" })
            )
          )
        );
      }
      node.append(el("table", null, body));
    });
  }

  // ---------------------------------------------------------------- 기준 사진

  let baselineKey = null;
  let baselines = [];

  function baselineMessage(text, cls) {
    ZC.clear($("baseline-message"));
    if (text) $("baseline-message").append(el("div", { class: cls || "note-box", role: "status", text: text }));
  }

  async function loadBaselines() {
    try {
      baselines = (await ZC.api("/api/baselines")).baselines;
    } catch (error) {
      baselines = [];
    }
    renderBaselines();
  }

  function renderBaselines() {
    const state = ZC.state;
    if (!state) return;
    const locked = state.locked;
    const info = state.loop.baseline;
    const current = baselines.find((b) => b.active) || null;
    ZC.renderIfChanged($("baseline-current"), [current, info, locked], (node) => {
      if (!current) {
        node.append(el("div", { class: "note-box", text: "아직 기준 사진이 없습니다. 구역이 비어 있고 물건이 제자리에 있을 때 '지금 사진으로 기준 잡기'를 눌러 주세요." }));
        return;
      }
      if (info && !info.ok) node.append(el("div", { class: "error-box", text: "기준 사진을 읽지 못했습니다. 다시 잡아 주세요." + (info.error ? " (" + info.error + ")" : "") }));
      node.append(el("p", null, el("strong", { text: "지금 쓰는 기준 사진" }), ": " + ZC.fmtFull(current.registered_at) + "에 등록" + (current.memo ? " · " + current.memo : "")));
    });
    ZC.renderIfChanged($("baseline-list"), [baselines, locked], (node) => {
      if (!baselines.length) {
        node.append(el("div", { class: "muted", text: "없습니다." }));
        return;
      }
      for (const b of baselines) {
        node.append(
          el(
            "div",
            { class: "thumb" + (b.active ? " active" : "") },
            el("img", { src: b.image_url + "?w=320", alt: ZC.fmtFull(b.registered_at) + "에 등록한 기준 사진", loading: "lazy" }),
            el("div", { text: ZC.fmtFull(b.registered_at) }),
            b.memo ? el("div", { class: "muted", text: b.memo }) : null,
            b.active
              ? el("span", { class: "tag high", text: "지금 쓰는 사진" })
              : el("button", { class: "small", type: "button", disabled: locked, onclick: () => restoreBaseline(b), text: "이 사진으로 되돌리기" })
          )
        );
      }
    });
    $("baseline-latest").disabled = locked || !state.loop.latest_photo;
    $("baseline-pick").disabled = locked;
    $("baseline-memo").disabled = locked;
  }

  const CHANGE_ASK = "기준 사진을 바꿀까요?\n새 기준 사진에는 구역이 비어 있고 물건이 제자리에 있어야 합니다.\n지난 기준 사진은 남아 있어 되돌릴 수 있습니다.";

  async function changeBaseline(call, done) {
    if (baselines.length && !confirm(CHANGE_ASK)) return;
    baselineMessage("");
    try {
      const res = await call();
      const warnings = (res && res.warnings) || [];
      baselineMessage(done + (warnings.length ? " " + warnings.join(" ") : ""), warnings.length ? "note-box" : "ok-box");
      $("baseline-memo").value = "";
    } catch (error) {
      baselineMessage(error.message, "error-box");
    }
    await ZC.refresh();
    await loadBaselines();
  }

  $("baseline-latest").addEventListener("click", () =>
    changeBaseline(() => ZC.api("/api/baseline/from-latest", { body: { memo: $("baseline-memo").value.trim() } }), "지금 사진을 기준 사진으로 잡았습니다.")
  );
  $("baseline-pick").addEventListener("click", () => $("baseline-file").click());
  $("baseline-file").addEventListener("change", async () => {
    const file = $("baseline-file").files[0];
    $("baseline-file").value = "";
    if (!file) return;
    await changeBaseline(
      () => ZC.api("/api/baseline/upload", { raw: file, rawType: file.type || "application/octet-stream", params: { memo: $("baseline-memo").value.trim() } }),
      "올린 사진(" + file.name + ")을 기준 사진으로 잡았습니다."
    );
  });
  function restoreBaseline(b) {
    return changeBaseline(() => ZC.api("/api/baselines/" + b.id + "/activate", { method: "POST" }), ZC.fmtFull(b.registered_at) + "에 등록한 기준 사진으로 되돌렸습니다.");
  }

  // ---------------------------------------------------------------- 시작

  ZC.init("zones", (state) => {
    zones = state.zones;
    buildForm();
    ZC.renderIfChanged($("lock-note"), state.locked, (node) => {
      if (state.locked) node.append(el("div", { class: "note-box", text: ZC.LOCKED_TEXT }));
    });
    renderBase(state);
    changed();
    renderZoneList();
    const key = JSON.stringify([state.loop.baseline && state.loop.baseline.id, state.loop.has_baseline]);
    if (key !== baselineKey) {
      baselineKey = key;
      loadBaselines();
    } else {
      renderBaselines();
    }
  });
})();
