// 사건: 왼쪽에 목록, 오른쪽에 고른 사건의 내용(증거 사진, 값의 흐름, '확인함', 정리 입력).
"use strict";

(function () {
  const el = ZC.el;
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  let selected = params.get("id"); // 고른 사건의 id
  let openOnly = !selected; // 다른 쪽에서 사건 하나를 열고 들어오면 닫힌 사건도 보이게 전체로 둔다
  let listBusy = false;
  let detailBusy = false;
  let detailFor = null; // 뼈대를 만든 사건의 id
  let parts = null; // 오른쪽의 조각들

  // ---------------------------------------------------------------- 목록

  function setFilter(open) {
    openOnly = open;
    $("filter-open").setAttribute("aria-pressed", String(open));
    $("filter-all").setAttribute("aria-pressed", String(!open));
    loadList();
  }
  $("filter-open").addEventListener("click", () => setFilter(true));
  $("filter-all").addEventListener("click", () => setFilter(false));
  $("filter-zone").addEventListener("change", loadList);
  $("filter-start").addEventListener("change", loadList);
  $("filter-end").addEventListener("change", loadList);
  $("filter-reset").addEventListener("click", () => {
    $("filter-start").value = "";
    $("filter-end").value = "";
    loadList();
  });

  // 구역 고르기: 지금 있는 구역만 둔다. 지워진 구역의 사건은 '모든 구역'에서 보인다.
  function renderZoneFilter(state) {
    const select = $("filter-zone");
    const model = state.zones.map((z) => [z.id, z.name]);
    if (select.__zcKey === JSON.stringify(model)) return;
    select.__zcKey = JSON.stringify(model);
    const keep = select.value;
    while (select.options.length > 1) select.remove(1);
    for (const z of state.zones) select.append(el("option", { value: z.id, text: z.name }));
    select.value = state.zones.some((z) => z.id === keep) ? keep : "";
  }

  async function loadList() {
    if (listBusy) return;
    listBusy = true;
    const start = $("filter-start").value;
    const end = $("filter-end").value;
    try {
      const data = await ZC.api("/api/events", {
        params: { open_only: openOnly ? "true" : null, zone_id: $("filter-zone").value, start: start, end: end, limit: 300 },
      });
      renderList(data);
    } catch (error) {
      ZC.clear($("list")).append(el("div", { class: "error-box", text: error.message }));
      $("list").__zcKey = null;
    } finally {
      listBusy = false;
    }
  }

  function renderList(data) {
    const events = data.events;
    const note = (openOnly ? "열린 사건 " : "사건 ") + data.total + "건" + (data.total > events.length ? " 가운데 최근 " + events.length + "건" : "");
    $("list-note").textContent = note;
    const model = [events.map((e) => [e.id, e.state, e.value, e.zone_name, e.acknowledged_at, e.closed_at, Math.floor(e.duration_s / 60)]), selected];
    ZC.renderIfChanged($("list"), model, (node) => {
      if (!events.length) {
        node.append(el("div", { class: "empty", text: openOnly ? "열려 있는 사건이 없습니다." : "고른 조건에 맞는 사건이 없습니다." }));
        return;
      }
      const body = el("tbody");
      for (const e of events) {
        const row = el(
          "tr",
          { class: "clickable" + (e.id === selected ? " selected" : ""), tabindex: "0", "aria-selected": e.id === selected ? "true" : "false" },
          el("td", null, el("strong", { text: e.zone_name || "지워진 구역" }), e.importance === "high" ? [" ", el("span", { class: "tag high", text: "중요" })] : null,
            el("div", null, ZC.valueBadge(e.value, e.value_label))),
          el("td", null, ZC.stateTag(e), e.acknowledged_at && e.open ? el("div", { class: "muted", text: "확인함" }) : null),
          el("td", { class: "nowrap" }, ZC.fmtTime(e.opened_at), el("div", { class: "muted", text: (e.open ? "" : "닫힘 · ") + ZC.fmtDuration(e.duration_s) }))
        );
        row.addEventListener("click", () => select(e.id));
        row.addEventListener("keydown", (event) => {
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            select(e.id);
          }
        });
        body.append(row);
      }
      node.append(el("table", null, el("thead", null, el("tr", null, el("th", { text: "구역과 값" }), el("th", { text: "상태" }), el("th", { text: "열린 때" }))), body));
    });
  }

  function select(id) {
    selected = id;
    history.replaceState(null, "", ZC.eventHref(id));
    loadList();
    loadDetail();
  }

  // ---------------------------------------------------------------- 고른 사건

  function buildDetail(id) {
    detailFor = id;
    const box = ZC.clear($("detail"));
    parts = {
      head: el("div"),
      actions: el("div"),
      facts: el("div"),
      evidence: el("div"),
      flow: el("div"),
      feedbackList: el("div"),
      feedbackMessage: el("div"),
    };
    const kinds = (ZC.meta && ZC.meta.labels.review) || {};
    const HINTS = {
      confirmed: "점검이 본 대로 실제로 그런 일이 있었습니다.",
      false_alarm: "실제로는 아무 일이 없었는데 점검이 잘못 봤습니다(그림자, 빛 반사 등).",
      occlusion_only: "사람이나 다른 물건에 잠깐 가려 그렇게 보였을 뿐입니다.",
    };
    const form = el("form", { id: "feedback-form", novalidate: true });
    const choices = el("div", { class: "review-choices" });
    for (const [kind, label] of Object.entries(kinds)) {
      choices.append(el("label", null, el("input", { type: "radio", name: "review", value: kind }), el("span", null, el("strong", { text: label }), el("span", { class: "hint", text: HINTS[kind] || "" }))));
    }
    const memo = el("textarea", { id: "feedback-memo", maxlength: "2000", placeholder: "예: 오전 입고 물량이 통로에 잠깐 쌓였음" });
    const save = el("button", { type: "submit", class: "primary", text: "남기기" });
    form.append(
      el("fieldset", { class: "field" }, el("legend", { text: "이 사건은 어땠나요?" }), choices),
      el("div", { class: "field" }, el("label", { for: "feedback-memo", text: "메모" }, " ", el("span", { class: "hint", text: "(안 적어도 됩니다)" })), memo),
      el("div", { class: "toolbar" }, save, el("span", { class: "hint", text: "남겨도 사건의 상태는 바뀌지 않습니다. 점검이 맞았는지 모아 보는 기록입니다." })),
      parts.feedbackMessage
    );
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const picked = form.querySelector('input[name="review"]:checked');
      if (!picked) return feedbackMessage("어땠는지 하나를 골라 주세요.", "error-box");
      save.disabled = true;
      try {
        await ZC.api("/api/events/" + encodeURIComponent(id) + "/feedback", { body: { kind: picked.value, memo: memo.value.trim() } });
        form.reset();
        feedbackMessage("남겼습니다.", "ok-box");
        await loadDetail();
      } catch (error) {
        feedbackMessage(error.message, "error-box");
      } finally {
        save.disabled = false;
      }
    });
    box.append(
      parts.head,
      parts.actions,
      parts.facts,
      el("h3", { style: "margin: 1.1rem 0 0.5rem", text: "증거 사진" }),
      parts.evidence,
      el("h3", { style: "margin: 1.1rem 0 0.5rem", text: "값의 흐름" }),
      parts.flow,
      el("h3", { style: "margin: 1.1rem 0 0.5rem", text: "정리" }),
      parts.feedbackList,
      form
    );
  }

  function feedbackMessage(text, cls) {
    ZC.clear(parts.feedbackMessage).append(el("div", { class: cls, role: "status", text: text }));
  }

  async function loadDetail() {
    if (!selected) return;
    if (detailBusy) return;
    detailBusy = true;
    const id = selected;
    let data;
    try {
      data = await ZC.api("/api/events/" + encodeURIComponent(id));
    } catch (error) {
      if (id === selected) {
        detailFor = null;
        ZC.clear($("detail")).append(el("div", { class: "error-box", text: error.message }));
      }
      return;
    } finally {
      detailBusy = false;
    }
    if (id !== selected) return;
    if (detailFor !== id) buildDetail(id);
    renderDetail(data);
  }

  function renderDetail(e) {
    ZC.renderIfChanged(parts.head, [e.zone_name, e.value, e.state, e.importance, e.kind, e.zone_deleted], (node) => {
      node.append(
        el("h2", { style: "margin-bottom: 0.4rem" }, (e.zone_name || "지워진 구역") + " · " + e.value_label),
        el(
          "div",
          { class: "toolbar", style: "margin-bottom: 0.6rem" },
          ZC.stateTag(e),
          e.importance_label ? el("span", { class: "tag" + (e.importance === "high" ? " high" : ""), text: e.importance_label }) : null,
          e.kind === "unseen" ? el("span", { class: "tag", text: "볼 수 없음이 이어진 사건" }) : null,
          e.zone_deleted ? el("span", { class: "tag", text: "구역이 지워짐" }) : null
        )
      );
    });

    ZC.renderIfChanged(parts.actions, [e.id, e.state, e.open, e.notified_at, e.acknowledged_at], (node) => {
      if (e.open && e.notified_at && !e.acknowledged_at) {
        const ack = el("button", { class: "primary", type: "button", text: "확인함" });
        ack.addEventListener("click", async () => {
          ack.disabled = true;
          try {
            await ZC.api(e.url + "/ack", { method: "POST" });
            await ZC.refresh();
            await loadDetail();
          } catch (error) {
            ack.disabled = false;
            alert(error.message);
          }
        });
        node.append(
          el("div", { class: "need-card", style: "margin-bottom: 0.8rem" },
            el("div", { class: "title", text: "알림을 보냈습니다. 확인했으면 눌러 주세요." }),
            el("div", { class: "line", text: e.importance === "high" ? "누르면 다시 알림이 멈춥니다. 사건은 물건이 제자리로 돌아와야 닫힙니다." : "사건은 물건이 제자리로 돌아와야 닫힙니다." }),
            el("div", { class: "actions" }, ack))
        );
      } else if (e.acknowledged_at) {
        node.append(el("div", { class: "ok-box", text: "확인함 · " + ZC.fmtTime(e.acknowledged_at) + (e.open ? " · 원래대로 돌아오면 닫힙니다." : "") }));
      }
    });

    const facts = [
      ["열린 때", ZC.fmtFull(e.opened_at)],
      ["알린 때", e.notified_at ? ZC.fmtFull(e.notified_at) : e.open ? "아직 알리지 않음(허용 시간 " + (e.zone ? ZC.fmtGrace(e.zone.grace_s) : "모름") + ")" : "알리지 않음"],
      e.renotified_at.length ? ["다시 알린 때", e.renotified_at.map((t) => ZC.fmtTime(t)).join(", ")] : null,
      ["닫힌 때", e.closed_at ? ZC.fmtFull(e.closed_at) : "열려 있음"],
      ["길이", ZC.fmtDuration(e.duration_s) + (e.open ? " (지금까지)" : "")],
      ["정상 아닌 사진", e.abnormal_count + "장"],
      ["마지막으로 본 때", ZC.fmtFull(e.last_seen_at)],
    ].filter(Boolean);
    ZC.renderIfChanged(parts.facts, [facts, e.related], (node) => {
      const dl = el("dl", { class: "facts" });
      for (const [k, v] of facts) dl.append(el("dt", { text: k }), el("dd", { text: v }));
      if (e.related.length) {
        dl.append(el("dt", { text: "관련 사건" }), el("dd", null, e.related.map((r, i) => [i ? ", " : "", el("a", { href: ZC.eventHref(r), text: r })])));
      }
      node.append(dl);
    });

    ZC.renderIfChanged(parts.evidence, e.evidence.map((r) => r.id), (node) => {
      if (!e.evidence.length) {
        node.append(el("div", { class: "muted", text: "남은 증거 사진이 없습니다. 사진은 사건이 열릴 때, 알릴 때, 닫힐 때만 남깁니다." }));
        return;
      }
      const grid = el("div", { class: "evidence" });
      for (const r of e.evidence) {
        const caption = r.kind_label + (r.scope_label ? " · " + r.scope_label : "") + " · " + ZC.fmtTime(r.captured_at);
        const shot = el("button", { type: "button", class: "shot", "aria-label": caption + " 크게 보기" }, el("img", { src: r.url + "?w=480", alt: caption, loading: "lazy" }));
        shot.addEventListener("click", () => lightbox(r.url + "?w=1920", caption));
        grid.append(el("figure", null, shot, el("figcaption", { text: caption })));
      }
      node.append(grid);
    });

    // 같은 값이 이어진 사진을 한 칸으로 묶는다
    const runs = [];
    for (const o of e.observations) {
      const last = runs[runs.length - 1];
      const key = o.value + "|" + (o.reason || "");
      if (last && last.key === key) {
        last.count++;
        last.end = o.captured_at;
      } else runs.push({ key: key, value: o.value, label: o.label, reason: o.reason_label, start: o.captured_at, end: o.captured_at, count: 1 });
    }
    ZC.renderIfChanged(parts.flow, runs, (node) => {
      if (!runs.length) {
        node.append(el("div", { class: "muted", text: "이 사건 동안의 기록이 없습니다." }));
        return;
      }
      const flow = el("div", { class: "flow", role: "list" });
      runs.forEach((r, i) => {
        if (i) flow.append(el("span", { "aria-hidden": "true", style: "align-self: center", text: "→" }));
        const when = r.count > 1 ? ZC.fmtTime(r.start) + "–" + ZC.fmtTime(r.end) + " · " + r.count + "장" : ZC.fmtTime(r.start);
        flow.append(el("div", { class: "step", role: "listitem" }, ZC.valueBadge(r.value, r.label, r.reason), el("span", { class: "when", text: when })));
      });
      node.append(flow, el("p", { class: "hint muted", text: "사진마다 이 구역을 어떻게 봤는지입니다. '사진 없음'과 '볼 수 없음'은 사건을 열거나 닫지 않습니다." }));
    });

    ZC.renderIfChanged(parts.feedbackList, e.feedback, (node) => {
      const shown = e.feedback.filter((f) => f.kind !== "acknowledged");
      if (!shown.length) return;
      const list = el("ul", { style: "margin: 0 0 0.8rem; padding-left: 1.2rem" });
      for (const f of shown) list.append(el("li", null, el("strong", { text: f.kind_label }), " · " + ZC.fmtTime(f.at) + (f.memo ? " · " + f.memo : "")));
      node.append(list);
    });
  }

  // ---------------------------------------------------------------- 사진 크게 보기

  function lightbox(url, caption) {
    const close = () => {
      box.remove();
      document.removeEventListener("keydown", onKey);
      opener && opener.focus && opener.focus();
    };
    const onKey = (event) => {
      if (event.key === "Escape") close();
    };
    const opener = document.activeElement;
    const closeButton = el("button", { type: "button", onclick: close, text: "닫기" });
    const box = el(
      "div",
      { id: "zc-lightbox", role: "dialog", "aria-modal": "true", "aria-label": caption },
      el("img", { src: url, alt: caption }),
      el("div", { class: "cap" }, el("span", { text: caption }), closeButton)
    );
    box.addEventListener("click", (event) => {
      if (event.target === box) close();
    });
    document.addEventListener("keydown", onKey);
    document.body.append(box);
    closeButton.focus();
  }

  // ---------------------------------------------------------------- 시작

  $("filter-open").setAttribute("aria-pressed", String(openOnly));
  $("filter-all").setAttribute("aria-pressed", String(!openOnly));
  ZC.init("events", (state) => {
    renderZoneFilter(state);
    loadList();
    if (selected) loadDetail();
  });
})();
