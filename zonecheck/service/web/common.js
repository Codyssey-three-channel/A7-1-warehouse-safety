// 모든 쪽이 함께 쓰는 것: 서버 부르기, 시각과 값의 표시, 위쪽 줄, 안내 띠, 알림, 사진 위에 구역 선 그리기.
// 빌드 단계가 없고 외부에서 불러오는 것이 없다. 쪽마다 이 파일 뒤에 그 쪽의 파일을 불러온다.
"use strict";

(function () {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const POLL_MS = 2000; // 상태를 다시 읽는 간격
  const ZC = (window.ZC = {});

  ZC.state = null; // 마지막으로 읽은 /api/state
  ZC.meta = null; // /api/meta (한 번만 읽는다)

  // ---------------------------------------------------------------- 서버 부르기

  // JSON API를 부른다. 실패하면 서버가 준 한국어 이유를 담은 Error를 던진다.
  ZC.api = async function (path, options) {
    const opt = options || {};
    let url = path;
    if (opt.params) {
      const q = new URLSearchParams();
      for (const [k, v] of Object.entries(opt.params)) {
        if (Array.isArray(v)) v.forEach((x) => q.append(k, x));
        else if (v !== null && v !== undefined && v !== "") q.append(k, v);
      }
      const text = q.toString();
      if (text) url += (url.includes("?") ? "&" : "?") + text;
    }
    const init = { method: opt.method || (opt.body !== undefined || opt.raw ? "POST" : "GET"), cache: "no-store" };
    if (opt.raw) {
      init.body = opt.raw;
      init.headers = { "Content-Type": opt.rawType || "application/octet-stream" };
    } else if (opt.body !== undefined) {
      init.body = JSON.stringify(opt.body);
      init.headers = { "Content-Type": "application/json" };
    }
    let res;
    try {
      res = await fetch(url, init);
    } catch (error) {
      const failed = new Error("서버에 닿지 않습니다. 서버가 켜져 있는지 확인해 주세요.");
      failed.offline = true;
      throw failed;
    }
    let data = null;
    try {
      data = await res.json();
    } catch (error) {
      data = null;
    }
    if (!res.ok) {
      const detail = data && typeof data.detail === "string" ? data.detail : "요청을 처리하지 못했습니다 (" + res.status + ").";
      const failed = new Error(detail);
      failed.status = res.status;
      throw failed;
    }
    return data;
  };

  // ---------------------------------------------------------------- 화면 조각 만들기

  // el("div", {class: "x", onclick: fn}, "글자", 다른요소, ...)
  ZC.el = function (tag, props) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "class") node.className = v;
      else if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else if (k === "disabled" || k === "checked" || k === "selected" || k === "open" || k === "hidden") node[k] = !!v;
      else if (k === "value") node.value = v;
      else node.setAttribute(k, v === true ? "" : v);
    }
    for (let i = 2; i < arguments.length; i++) append(node, arguments[i]);
    return node;
  };
  function append(node, kid) {
    if (kid === null || kid === undefined || kid === false) return;
    if (Array.isArray(kid)) kid.forEach((k) => append(node, k));
    else node.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  const el = ZC.el;

  ZC.svg = function (tag, attrs) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "text") node.textContent = v;
      else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
      else node.setAttribute(k, v);
    }
    for (let i = 2; i < arguments.length; i++) if (arguments[i]) node.append(arguments[i]);
    return node;
  };

  ZC.clear = function (node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  };

  // 같은 내용이면 다시 그리지 않는다. 2초마다 화면을 갈아 치우면 누르던 단추와 적던 글이 사라진다.
  ZC.renderIfChanged = function (node, model, draw) {
    const key = JSON.stringify(model);
    if (node.__zcKey === key) return false;
    node.__zcKey = key;
    ZC.clear(node);
    draw(node);
    return true;
  };

  // ---------------------------------------------------------------- 시각과 길이

  // 서버의 시각은 시간대 없는 현장 시각이다. 소수 초는 세 자리까지만 남겨 읽는다(Safari).
  ZC.parseTime = function (iso) {
    if (!iso) return null;
    const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?/.exec(iso);
    if (!m) return null;
    return new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0), +((m[7] || "0").padEnd(3, "0")));
  };
  const two = (n) => String(n).padStart(2, "0");
  ZC.toIso = function (date) {
    return (
      date.getFullYear() + "-" + two(date.getMonth() + 1) + "-" + two(date.getDate()) +
      "T" + two(date.getHours()) + ":" + two(date.getMinutes()) + ":" + two(date.getSeconds())
    );
  };
  ZC.now = function () {
    return (ZC.state && ZC.parseTime(ZC.state.now)) || new Date();
  };
  // 같은 날이면 "09:35", 다른 날이면 "12-21 09:35"
  ZC.fmtTime = function (iso, withSeconds) {
    const d = ZC.parseTime(iso);
    if (!d) return "";
    const now = ZC.now();
    const hm = two(d.getHours()) + ":" + two(d.getMinutes()) + (withSeconds ? ":" + two(d.getSeconds()) : "");
    const sameDay = d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
    return sameDay ? hm : two(d.getMonth() + 1) + "-" + two(d.getDate()) + " " + hm;
  };
  ZC.fmtFull = function (iso) {
    const d = ZC.parseTime(iso);
    if (!d) return "";
    return d.getFullYear() + "-" + two(d.getMonth() + 1) + "-" + two(d.getDate()) + " " + two(d.getHours()) + ":" + two(d.getMinutes());
  };
  // 길이를 "45초", "12분", "1시간 5분", "2일 3시간"처럼 적는다.
  ZC.fmtDuration = function (seconds) {
    if (seconds === null || seconds === undefined || isNaN(seconds)) return "";
    const s = Math.max(0, Math.round(seconds));
    if (s < 60) return s + "초";
    const m = Math.floor(s / 60);
    if (m < 60) return m + "분";
    const h = Math.floor(m / 60);
    if (h < 24) return h + "시간" + (m % 60 ? " " + (m % 60) + "분" : "");
    const d = Math.floor(h / 24);
    return d + "일" + (h % 24 ? " " + (h % 24) + "시간" : "");
  };
  // 허용 시간: 0이면 기다리지 않고 두 번째 사진에서 알린다
  ZC.fmtGrace = function (seconds) {
    return seconds > 0 ? ZC.fmtDuration(seconds) : "없음";
  };
  ZC.fmtPercent = function (ratio) {
    if (ratio === null || ratio === undefined) return "–";
    const p = Math.round(ratio * 1000) / 10;
    return (Number.isInteger(p) ? String(p) : p.toFixed(1)) + "%";
  };
  // datetime-local 입력의 값("2026-12-21T09:30")
  ZC.toInput = function (date) {
    return ZC.toIso(date).slice(0, 16);
  };

  // ---------------------------------------------------------------- 값의 표시

  // 다섯 묶음마다 모양이 다른 표식을 쓴다. 색은 app.css 한곳에 있다.
  const MARKS = { normal: "✓", abnormal: "!", unseen: "?", no_photo: "–", no_record: "·" };
  ZC.GROUPS = ["normal", "abnormal", "unseen", "no_photo", "no_record"];

  ZC.groupOf = function (value) {
    const map = (ZC.meta && ZC.meta.labels.value_group) || {};
    return map[value] || "no_record";
  };
  ZC.label = function (kind, key) {
    const map = (ZC.meta && ZC.meta.labels[kind]) || {};
    return map[key] || key || "";
  };
  ZC.mark = function (group) {
    return el("span", { class: "mark g-" + group, "aria-hidden": "true", text: MARKS[group] || "·" });
  };
  // 값 하나: 표식 + 이름 (+ 이유)
  ZC.valueBadge = function (value, label, reasonLabel) {
    const group = value ? ZC.groupOf(value) : "no_record";
    const text = (label || ZC.label("value", value) || "점검 전") + (reasonLabel ? " (" + reasonLabel + ")" : "");
    return el("span", { class: "value g-" + group }, ZC.mark(group), text);
  };
  ZC.stateTag = function (event) {
    return el("span", { class: "tag state-" + event.state, text: event.state_label });
  };
  ZC.eventHref = function (eventId) {
    return "events.html?id=" + encodeURIComponent(eventId);
  };

  // ---------------------------------------------------------------- 사진 위에 구역 선 그리기

  // 사진과 그 위의 그림판. 그림판의 좌표는 화면의 화소이고, 사진의 화소 좌표에는 scale을 곱해 그린다.
  ZC.PhotoView = function (container, extraClass) {
    this.root = el("div", { class: "photo" + (extraClass ? " " + extraClass : "") });
    this.img = el("img", { alt: "" });
    this.svg = ZC.svg("svg");
    this.note = el("div", { class: "placeholder hidden" });
    this.root.append(this.img, this.svg, this.note);
    container.append(this.root);
    this.natural = null; // 원래 사진의 크기 {w, h}
    this.url = null;
    this.draw = null; // (svg, scale) => void
    this.img.addEventListener("load", () => this.redraw());
    if (window.ResizeObserver) new ResizeObserver(() => this.redraw()).observe(this.root);
    else window.addEventListener("resize", () => this.redraw());
  };
  ZC.PhotoView.prototype.setImage = function (url, width, height, alt) {
    this.note.classList.add("hidden");
    this.img.classList.remove("hidden");
    this.natural = width && height ? { w: width, h: height } : null;
    if (alt) this.img.alt = alt;
    if (url !== this.url) {
      this.url = url;
      this.img.src = url;
    }
    this.redraw();
  };
  ZC.PhotoView.prototype.setPlaceholder = function (text) {
    this.url = null;
    this.natural = null;
    this.img.removeAttribute("src");
    this.img.classList.add("hidden");
    this.note.textContent = text;
    this.note.classList.remove("hidden");
    ZC.clear(this.svg);
  };
  ZC.PhotoView.prototype.scale = function () {
    const width = this.img.clientWidth;
    if (!this.natural || !width) return 0;
    return width / this.natural.w;
  };
  ZC.PhotoView.prototype.redraw = function () {
    ZC.clear(this.svg);
    this.svg.__labels = []; // 이미 그린 이름표의 자리(겹치지 않게 비킨다)
    const scale = this.scale();
    if (scale && this.draw) this.draw(this.svg, scale);
  };
  // 누른 자리를 원래 사진의 화소 좌표로 (사진 밖으로 나가지 않게 자른다)
  ZC.PhotoView.prototype.toNatural = function (event) {
    const box = this.svg.getBoundingClientRect();
    const scale = this.scale();
    if (!scale) return null;
    const x = Math.min(this.natural.w, Math.max(0, (event.clientX - box.left) / scale));
    const y = Math.min(this.natural.h, Math.max(0, (event.clientY - box.top) / scale));
    return [Math.round(x * 10) / 10, Math.round(y * 10) / 10];
  };

  const points = (polygon, scale) => polygon.map((p) => (p[0] * scale).toFixed(1) + "," + (p[1] * scale).toFixed(1)).join(" ");
  ZC.scaledPoints = points;

  // 구역 하나를 그린다. cls는 선의 꼴을 정하는 묶음 이름(g-normal 등), label은 구역 위에 적을 글자.
  ZC.drawZone = function (svg, polygon, scale, options) {
    const opt = options || {};
    const cls = opt.cls || "g-no_record";
    const pts = points(polygon, scale);
    const group = ZC.svg("g", { class: cls });
    if (!opt.plain) group.append(ZC.svg("polygon", { points: pts, class: "zone-halo" }));
    const shape = ZC.svg("polygon", { points: pts, class: "zone-shape " + cls + (opt.extra ? " " + opt.extra : "") });
    group.append(shape);
    if (opt.title) shape.append(ZC.svg("title", { text: opt.title }));
    svg.append(group);
    if (opt.label) {
      const xs = polygon.map((p) => p[0] * scale);
      const ys = polygon.map((p) => p[1] * scale);
      const label = ZC.svg("g", { class: "zone-label " + cls + (opt.extra ? " " + opt.extra : "") });
      const text = ZC.svg("text", { text: opt.label });
      const rect = ZC.svg("rect", { rx: 3 });
      label.append(rect, text);
      svg.append(label);
      const width = text.getComputedTextLength() + 12;
      const box = svg.getBoundingClientRect();
      const x = Math.max(2, Math.min(Math.min.apply(null, xs), box.width - width - 2));
      let y = Math.max(2, Math.min.apply(null, ys) - 24);
      const placed = svg.__labels || (svg.__labels = []);
      for (let tries = 0; tries < 8; tries++) {
        const hit = placed.find((b) => x < b.x + b.w && b.x < x + width && Math.abs(b.y - y) < 22);
        if (!hit) break;
        y = hit.y + 22;
      }
      placed.push({ x: x, y: y, w: width });
      rect.setAttribute("x", x);
      rect.setAttribute("y", y);
      rect.setAttribute("width", width);
      rect.setAttribute("height", 20);
      text.setAttribute("x", x + 6);
      text.setAttribute("y", y + 14.5);
    }
    return shape;
  };

  // ---------------------------------------------------------------- 위쪽 줄

  const PAGES = [
    ["dashboard", "index.html", "현황판"],
    ["zones", "zones.html", "구역 등록"],
    ["events", "events.html", "사건"],
    ["report", "report.html", "리포트"],
  ];
  let page = "";
  let clockBox, bellButton, bellCount, noticePanel;

  function buildHeader() {
    const header = document.getElementById("zc-header");
    clockBox = el("div", { class: "clock" }, el("div", { class: "what", text: "지금" }), el("div", { class: "when", text: "–" }));
    bellCount = el("span", { class: "count", text: "0" });
    bellButton = el("button", { class: "bell", type: "button", "aria-expanded": "false", onclick: toggleNotices }, "알림", bellCount);
    header.append(
      el("span", { class: "brand", text: "구역 점검" }),
      el("nav", { "aria-label": "쪽 이동" }, PAGES.map(([key, href, name]) => el("a", { href: href, class: key === page ? "current" : null, text: name }))),
      el("span", { class: "spacer" }),
      clockBox,
      bellButton
    );
    document.addEventListener("click", (event) => {
      if (noticePanel && !noticePanel.contains(event.target) && !bellButton.contains(event.target)) closeNotices();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") closeNotices();
    });
  }

  function updateHeader(state) {
    const clock = state.loop.clock;
    const replay = clock.kind !== "system";
    let what = "지금";
    if (replay) {
      what = "재생 시각";
      if (clock.kind === "scaled") what += " · " + (Math.round(clock.speed * 10) / 10) + "배";
      else what += " · 멈춤";
    }
    clockBox.className = "clock" + (replay ? " replay" : "");
    clockBox.firstChild.textContent = what;
    clockBox.lastChild.textContent = ZC.fmtFull(state.now) + ":" + state.now.slice(17, 19);
    const unseen = state.unseen_notices;
    bellCount.textContent = unseen;
    bellButton.classList.toggle("has-unseen", unseen > 0);
    bellButton.setAttribute("aria-label", "알림, 안 본 알림 " + unseen + "건");
  }

  // ---------------------------------------------------------------- 알림 목록과 쪽지

  function closeNotices() {
    if (noticePanel) {
      noticePanel.remove();
      noticePanel = null;
      bellButton.setAttribute("aria-expanded", "false");
    }
  }

  async function toggleNotices() {
    if (noticePanel) return closeNotices();
    noticePanel = el("div", { id: "zc-notices", role: "dialog", "aria-label": "알림 목록" }, el("div", { class: "empty", text: "읽는 중…" }));
    document.getElementById("zc-header").append(noticePanel);
    bellButton.setAttribute("aria-expanded", "true");
    await fillNotices();
  }

  async function fillNotices() {
    if (!noticePanel) return;
    let data;
    try {
      data = await ZC.api("/api/notices", { params: { limit: 30 } });
    } catch (error) {
      ZC.clear(noticePanel).append(el("div", { class: "empty", text: error.message }));
      return;
    }
    if (!noticePanel) return;
    const list = el("ul");
    for (const n of data.notices) {
      list.append(
        el(
          "li",
          { class: n.seen ? null : "unseen" },
          el("button", { type: "button", onclick: () => ZC.openNotice(n) }, n.text, el("span", { class: "when", text: ZC.fmtTime(n.at) + (n.seen ? " · 본 알림" : " · 안 본 알림") }))
        )
      );
    }
    const sound = soundOn();
    ZC.clear(noticePanel).append(
      el(
        "header",
        null,
        el("strong", { text: "알림 (안 본 것 " + data.unseen + "건)" }),
        el("button", { class: "small", type: "button", disabled: data.unseen === 0, onclick: markAllSeen, text: "모두 본 것으로" })
      ),
      data.notices.length ? list : el("div", { class: "empty", text: "아직 알림이 없습니다." }),
      el(
        "div",
        { class: "foot" },
        el("span", { class: "muted", text: "누르면 그 사건으로 갑니다." }),
        el("button", { class: "small", type: "button", "aria-pressed": sound ? "true" : "false", onclick: toggleSound, text: sound ? "알림 소리 켜짐" : "알림 소리 꺼짐" })
      )
    );
  }

  async function markAllSeen() {
    try {
      await ZC.api("/api/notices/seen", { method: "POST" });
    } catch (error) {
      alert(error.message);
    }
    await ZC.refresh();
    await fillNotices();
  }

  // 알림을 본 것으로 표시하고 그 사건으로 간다.
  ZC.openNotice = async function (notice) {
    try {
      if (!notice.seen) await ZC.api("/api/notices/seen", { body: { ids: [notice.id] } });
    } catch (error) {
      // 표시하지 못해도 사건으로는 간다
    }
    location.href = ZC.eventHref(notice.event_id);
  };

  const soundOn = () => localStorage.getItem("zc.sound") === "on";
  let audio = null;
  function toggleSound() {
    localStorage.setItem("zc.sound", soundOn() ? "off" : "on");
    if (soundOn()) beep(); // 누른 김에 한 번 울려 브라우저의 소리 허용을 받는다
    fillNotices();
  }
  function beep() {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      audio = audio || new Ctx();
      if (audio.state === "suspended") audio.resume();
      const osc = audio.createOscillator();
      const gain = audio.createGain();
      osc.frequency.value = 880;
      gain.gain.setValueAtTime(0.15, audio.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.5);
      osc.connect(gain).connect(audio.destination);
      osc.start();
      osc.stop(audio.currentTime + 0.5);
    } catch (error) {
      // 소리를 낼 수 없는 브라우저에서는 조용히 넘어간다
    }
  }

  let lastUnseen = null;
  async function checkNewNotices(state) {
    const unseen = state.unseen_notices;
    // 안 본 알림이 없을 때 연 쪽이면, 이 뒤에 생기는 알림은 모두 새것이다
    if (lastUnseen === null && unseen === 0 && sessionStorage.getItem("zc.lastNotice") === null) sessionStorage.setItem("zc.lastNotice", "0");
    const changed = lastUnseen === null || unseen !== lastUnseen;
    lastUnseen = unseen;
    if (!changed || unseen === 0) return;
    let data;
    try {
      data = await ZC.api("/api/notices", { params: { unseen_only: true, limit: 10 } });
    } catch (error) {
      return;
    }
    const stored = sessionStorage.getItem("zc.lastNotice");
    const top = data.notices.reduce((m, n) => Math.max(m, n.id), 0);
    let last = stored === null ? top : Number(stored); // 처음 연 쪽에서는 지난 알림을 쪽지로 띄우지 않는다
    if (top < last) last = 0; // 자료 폴더가 바뀌어 번호가 다시 시작됐다
    const fresh = data.notices.filter((n) => n.id > last).reverse();
    sessionStorage.setItem("zc.lastNotice", String(Math.max(top, last)));
    if (!fresh.length) return;
    fresh.slice(-3).forEach(showToast);
    if (soundOn()) beep();
  }

  function showToast(notice) {
    let box = document.getElementById("zc-toasts");
    if (!box) {
      box = el("div", { id: "zc-toasts", role: "status", "aria-live": "polite" });
      document.body.append(box);
    }
    const toast = el(
      "div",
      { class: "toast" },
      el("div", { class: "title", text: notice.kind_label + " · " + (notice.zone_name || "") }),
      el("div", { text: notice.value_label + " · " + ZC.fmtTime(notice.at) }),
      el(
        "div",
        { class: "actions" },
        el("button", { class: "primary small", type: "button", onclick: () => ZC.openNotice(notice), text: "사건 보기" }),
        el("button", { class: "small", type: "button", onclick: () => toast.remove(), text: "닫기" })
      )
    );
    box.append(toast);
    while (box.children.length > 4) box.firstChild.remove();
  }

  // ---------------------------------------------------------------- 안내 띠

  let offline = null;
  const extraBanners = []; // 쪽이 더하는 안내: (state) => [{cls, what, text, href, link}] 또는 null

  ZC.addBanner = function (fn) {
    extraBanners.push(fn);
  };

  function banners(state) {
    const list = [];
    if (offline) list.push({ cls: "error", what: "연결 끊김", text: offline });
    if (!state) return list;
    const loop = state.loop;
    if (!loop.running) list.push({ cls: "", what: "점검 멈춤", text: "점검이 돌고 있지 않습니다. 서버를 다시 켜 주세요." });
    if (loop.not_ready_message) {
      const toZones = loop.not_ready === "no_zones";
      list.push({
        cls: "",
        what: "점검 준비 전",
        text: loop.not_ready_message,
        href: toZones ? "zones.html" : "zones.html#baseline",
        link: toZones ? "구역 그리러 가기" : "기준 사진 잡으러 가기",
      });
    }
    if (loop.suggest_rebaseline.active) {
      list.push({ cls: "alert", what: "기준 사진 확인", text: loop.suggest_rebaseline.message, href: "zones.html#baseline", link: "기준 사진 다시 잡기" });
    }
    if (loop.precomputed_detections) {
      list.push({ cls: "info", what: "미리 계산한 탐지", text: "'다른 물건'과 '수량 다름'은 이 사진들에서 미리 계산해 둔 탐지 결과로 봅니다. 새 사진에는 답하지 못합니다." });
    }
    if (loop.source.waiting_setup) {
      list.push({ cls: "info", what: "재생 기다리는 중", text: "기준 사진과 구역을 등록하면 사진 묶음의 재생이 이어집니다." });
    }
    for (const fn of extraBanners) (fn(state) || []).forEach((b) => list.push(b));
    return list;
  }

  function renderBanners() {
    const box = document.getElementById("zc-banners");
    ZC.renderIfChanged(box, banners(ZC.state), (node) => {
      for (const b of banners(ZC.state)) {
        node.append(
          el(
            "div",
            { class: "banner " + (b.cls || ""), role: b.cls === "error" || b.cls === "alert" ? "alert" : "status" },
            el("span", { class: "what", text: b.what }),
            el("span", { class: "grow", text: b.text }),
            b.href ? el("a", { class: "button", href: b.href, text: b.link }) : null
          )
        );
      }
    });
  }

  // ---------------------------------------------------------------- 상태를 주기적으로 읽기

  const listeners = [];
  let timer = null;
  let busy = false;

  async function poll() {
    if (busy) return;
    busy = true;
    try {
      if (!ZC.meta) ZC.meta = await ZC.api("/api/meta");
      const state = await ZC.api("/api/state");
      offline = null;
      ZC.state = state;
      updateHeader(state);
      renderBanners();
      for (const fn of listeners) {
        try {
          fn(state);
        } catch (error) {
          console.error(error);
        }
      }
      checkNewNotices(state);
    } catch (error) {
      offline = error.message;
      renderBanners();
    } finally {
      busy = false;
    }
  }

  // 무언가를 바꾼 뒤 곧바로 다시 읽는다.
  ZC.refresh = async function () {
    clearTimeout(timer);
    await poll();
    timer = setTimeout(loopPoll, POLL_MS);
  };
  async function loopPoll() {
    await poll();
    timer = setTimeout(loopPoll, POLL_MS);
  }

  ZC.locked = function () {
    return !!(ZC.state && ZC.state.locked);
  };
  ZC.LOCKED_TEXT = "시연판에서는 등록, 삭제, 재생 조작이 잠겨 있습니다. 보기와 '확인함', 정리 입력은 할 수 있습니다.";

  // 쪽을 시작한다. onState는 상태를 읽을 때마다 불린다.
  ZC.init = async function (pageKey, onState) {
    page = pageKey;
    buildHeader();
    if (onState) listeners.push(onState);
    try {
      ZC.meta = await ZC.api("/api/meta");
    } catch (error) {
      offline = error.message;
      renderBanners();
    }
    await loopPoll();
  };
})();
