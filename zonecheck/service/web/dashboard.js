// 현황판: 가장 최근 사진 위에 구역 선을 그리고, 지금 손봐야 할 곳을 맨 위에 보인다.
"use strict";

(function () {
  const el = ZC.el;
  const photo = new ZC.PhotoView(document.getElementById("photo"));
  let hotZone = null; // 손을 올린 구역
  let zones = [];

  const needsCheck = (zone) => zone.open_events.some((e) => e.state === "needs_check");
  const groupOfZone = (zone) => (zone.latest ? zone.latest.group : "no_record");

  // ---- 사진과 구역 선

  photo.draw = function (svg, scale) {
    for (const zone of zones) {
      const group = groupOfZone(zone);
      const value = zone.latest ? zone.latest.label : "점검 전";
      const extra = (needsCheck(zone) ? "needs-check " : "") + (hotZone === zone.id ? "hot" : "");
      const shape = ZC.drawZone(svg, zone.polygon, scale, {
        cls: "g-" + group,
        extra: extra.trim(),
        label: zone.name + " · " + value + (needsCheck(zone) ? " · 확인 필요" : ""),
        title: zone.name + ": " + value,
      });
      shape.addEventListener("mouseenter", () => setHot(zone.id));
      shape.addEventListener("mouseleave", () => setHot(null));
    }
  };

  function setHot(id) {
    if (hotZone === id) return;
    hotZone = id;
    photo.redraw();
    document.querySelectorAll("#zones li").forEach((li) => li.classList.toggle("hot", li.dataset.zone === id));
  }

  function renderPhoto(state) {
    const loop = state.loop;
    const latest = loop.latest_photo;
    const caption = document.getElementById("caption");
    if (latest) {
      photo.setImage("/api/photos/latest?w=1600&t=" + encodeURIComponent(latest.captured_at), latest.width, latest.height, "가장 최근 사진");
    } else if (loop.baseline && loop.baseline.ok) {
      photo.setImage("/api/baseline/image?w=1600&v=" + loop.baseline.id, loop.baseline.width, loop.baseline.height, "기준 사진");
    } else {
      photo.setPlaceholder("아직 들어온 사진이 없습니다. 사진이 들어오면 여기에 보입니다.");
    }
    ZC.renderIfChanged(caption, [latest, loop.baseline && loop.baseline.id, loop.source.label, loop.photo_interval_s], (node) => {
      if (latest) node.append(el("span", { text: ZC.fmtTime(latest.captured_at) + "에 찍은 사진" }));
      else if (loop.baseline && loop.baseline.ok) node.append(el("span", { text: "기준 사진을 보이고 있습니다(아직 들어온 사진이 없음)" }));
      node.append(el("span", { text: loop.source.kind === "none" ? "들어오는 사진 없음" : "사진 입력: " + loop.source.label }));
      if (loop.photo_interval_s) node.append(el("span", { text: "사진은 약 " + ZC.fmtDuration(loop.photo_interval_s) + "마다 들어옵니다" }));
    });
  }

  // ---- 맨 위의 한 줄: 지금 손봐야 할 곳이 있는가

  function renderHeadline(state) {
    const open = state.open_events.filter((e) => e.state === "needs_check");
    const waiting = open.filter((e) => !e.acknowledged_at);
    const count = (group) => state.zones.filter((z) => groupOfZone(z) === group).length;
    const watching = state.open_events.filter((e) => e.state === "watching").length;
    let group, big, sub;
    if (!state.loop.ready) {
      group = "no_photo";
      big = "점검 준비 전입니다";
      sub = state.loop.not_ready_message || "";
    } else if (waiting.length) {
      group = "abnormal";
      big = "지금 확인이 필요한 곳이 " + waiting.length + "곳 있습니다";
      sub = "아래에서 내용을 보고, 확인했으면 '확인함'을 눌러 주세요.";
    } else if (open.length) {
      group = "abnormal";
      big = "확인한 사건 " + open.length + "건이 아직 열려 있습니다";
      sub = "원래대로 돌아오면 저절로 닫힙니다.";
    } else if (state.zones.length && count("no_photo") === state.zones.length) {
      group = "no_photo";
      big = "사진이 들어오지 않고 있습니다";
      sub = "카메라나 사진이 떨어지는 폴더를 확인해 주세요.";
    } else {
      group = "normal";
      big = "지금 손볼 곳이 없습니다";
      const parts = [];
      if (watching) parts.push("지켜보는 중 " + watching + "곳");
      if (count("unseen")) parts.push("볼 수 없는 구역 " + count("unseen") + "곳");
      if (count("no_photo")) parts.push("사진 없는 구역 " + count("no_photo") + "곳");
      sub = parts.join(" · ");
    }
    ZC.renderIfChanged(document.getElementById("headline"), [group, big, sub], (node) => {
      node.append(el("div", { class: "headline g-" + group }, ZC.mark(group), el("div", null, el("div", { class: "big", text: big }), sub ? el("div", { text: sub }) : null)));
    });
  }

  // ---- '확인 필요' 사건: 가장 눈에 띄게, 그 자리에서 '확인함'

  async function acknowledge(event, button) {
    button.disabled = true;
    try {
      await ZC.api(event.url + "/ack", { method: "POST" });
      await ZC.refresh();
    } catch (error) {
      button.disabled = false;
      alert(error.message);
    }
  }

  function renderNeeds(state) {
    const open = state.open_events.filter((e) => e.state === "needs_check");
    const model = open.map((e) => [e.id, e.value, e.acknowledged_at, Math.floor(e.duration_s / 60), e.renotified_at.length]);
    ZC.renderIfChanged(document.getElementById("needs"), model, (node) => {
      for (const e of open) {
        const acked = !!e.acknowledged_at;
        const ack = el("button", { class: "primary", type: "button", text: "확인함" });
        ack.addEventListener("click", () => acknowledge(e, ack));
        node.append(
          el(
            "div",
            { class: "need-card" + (acked ? " acked" : ""), onmouseenter: () => setHot(e.zone_id), onmouseleave: () => setHot(null) },
            el("div", { class: "title" }, e.zone_name || "지워진 구역", " · ", e.value_label),
            el("div", { class: "line" }, ZC.stateTag(e), " ", e.importance === "high" ? el("span", { class: "tag high", text: "중요" }) : null),
            el("div", { class: "line", text: ZC.fmtTime(e.opened_at) + "부터 " + ZC.fmtDuration(e.duration_s) + "째 · 알린 때 " + ZC.fmtTime(e.notified_at) }),
            el(
              "div",
              { class: "actions" },
              acked ? el("span", { text: "확인함 " + ZC.fmtTime(e.acknowledged_at) + " · 원래대로 돌아오면 닫힙니다" }) : ack,
              el("a", { class: "button", href: ZC.eventHref(e.id), text: "자세히 보기" })
            )
          )
        );
      }
    });
  }

  // ---- 구역 목록

  function renderZones(state) {
    const model = state.zones.map((z) => [
      z.id, z.name, z.kind, z.importance, z.latest && [z.latest.value, z.latest.reason, z.latest.note, z.latest.captured_at],
      z.no_photo_since, z.cadence.message,
      z.open_events.map((e) => [e.id, e.state, Math.floor(e.duration_s / 60), e.acknowledged_at]),
    ]);
    ZC.renderIfChanged(document.getElementById("zones"), model, (node) => {
      if (!state.zones.length) {
        node.append(el("li", { class: "empty" }, "등록한 구역이 없습니다. ", el("a", { href: "zones.html", text: "구역 그리러 가기" })));
        return;
      }
      for (const z of state.zones) {
        const latest = z.latest;
        const li = el("li", { "data-zone": z.id, class: hotZone === z.id ? "hot" : null, onmouseenter: () => setHot(z.id), onmouseleave: () => setHot(null) });
        li.append(
          el(
            "div",
            { class: "top" },
            el("span", { class: "name", text: z.name }),
            latest ? ZC.valueBadge(latest.value, latest.label, latest.reason_label) : ZC.valueBadge(null, "점검 전"),
            el("span", { class: "tag", text: z.kind_label }),
            z.importance === "high" ? el("span", { class: "tag high", text: z.importance_label }) : null
          )
        );
        if (latest) {
          const when = latest.value === "no_photo" ? ZC.fmtTime(latest.captured_at) + "부터 사진이 없습니다" : ZC.fmtTime(latest.captured_at) + "에 찍은 사진으로 봤습니다";
          li.append(el("div", { class: "sub", text: when + (latest.note ? " · 근거: " + latest.note : "") }));
        } else {
          li.append(el("div", { class: "sub", text: "아직 이 구역을 본 사진이 없습니다." }));
        }
        for (const e of z.open_events) {
          const rest = e.state === "watching" ? " (허용 시간 " + ZC.fmtGrace(z.grace_s) + ")" : e.acknowledged_at ? " · 확인함" : "";
          li.append(
            el("div", { class: "event-line" }, ZC.stateTag(e), " " + ZC.fmtTime(e.opened_at) + "부터 " + ZC.fmtDuration(e.duration_s) + "째" + rest + " ", el("a", { href: ZC.eventHref(e.id), text: "사건 보기" }))
          );
        }
        if (z.cadence.message) li.append(el("div", { class: "note-box", text: z.cadence.message }));
        node.append(li);
      }
    });
  }

  // ---- 건너뛰거나 실패한 일

  function renderProblems(state) {
    const problems = state.loop.problems;
    document.getElementById("problems-title").textContent = "건너뛰거나 실패한 일 (최근 " + problems.length + "건)";
    ZC.renderIfChanged(document.getElementById("problems"), problems, (node) => {
      if (!problems.length) {
        node.append(el("div", { class: "empty", text: "없습니다." }));
        return;
      }
      const list = el("ul");
      for (const p of problems) list.append(el("li", { text: ZC.fmtTime(p.at, true) + " · " + p.message + (p.photo ? " (" + p.photo + ")" : "") }));
      node.append(list);
    });
  }

  ZC.init("dashboard", (state) => {
    zones = state.zones;
    renderHeadline(state);
    renderNeeds(state);
    renderPhoto(state);
    photo.redraw();
    renderZones(state);
    renderProblems(state);
    ZC.renderReplay(state);
  });
})();
