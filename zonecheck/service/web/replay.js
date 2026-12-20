// 사진 묶음 재생(시연용): 묶음 고르기, 빠르기, 시작·일시정지·이어 가기·멈춤, 진행 정도.
"use strict";

(function () {
  const el = ZC.el;
  const SPEEDS = [
    [1, "1배 (실제 빠르기)"],
    [10, "10배"],
    [60, "60배 (1초에 1분)"],
    [300, "300배 (1초에 5분)"],
    [600, "600배 (1초에 10분)"],
  ];
  let built = false;
  let bundles = [];
  let bundleSelect, folderInput, speedSelect, importBox, importRow, statusBox, messageBox, buttons;
  let opened = false;

  function selectedBundle() {
    return bundles.find((b) => b.folder === bundleSelect.value) || null;
  }

  function build(box, state) {
    built = true;
    bundleSelect = el("select", { id: "replay-bundle", onchange: onBundleChange });
    folderInput = el("input", { id: "replay-folder", type: "text", size: 40, placeholder: "사진 묶음이 든 폴더의 경로" });
    speedSelect = el("select", { id: "replay-speed", onchange: onSpeedChange });
    const base = state.loop.source.speed || (ZC.meta && ZC.meta.settings.replay_speed) || 60;
    const speeds = SPEEDS.some(([v]) => v === base) ? SPEEDS : SPEEDS.concat([[base, base + "배"]]);
    for (const [value, name] of speeds) speedSelect.append(el("option", { value: value, text: name, selected: value === base }));
    importBox = el("input", { type: "checkbox", id: "replay-import" });
    importRow = el("div", { class: "field hidden" }, el("label", { class: "choices" }, importBox, " 이 묶음에 든 구역과 기준 사진도 함께 등록"));
    statusBox = el("div", { id: "replay-status" });
    messageBox = el("div", { id: "replay-message" });
    buttons = {
      start: el("button", { class: "primary", type: "button", onclick: start, text: "시작" }),
      pause: el("button", { type: "button", onclick: () => act("pause"), text: "일시정지" }),
      resume: el("button", { type: "button", onclick: () => act("resume"), text: "이어 가기" }),
      stop: el("button", { type: "button", onclick: () => act("stop"), text: "멈춤" }),
    };
    box.append(
      statusBox,
      el("div", { class: "field" }, el("label", { for: "replay-bundle", text: "사진 묶음" }), bundleSelect, " ", folderInput),
      importRow,
      el("div", { class: "field" }, el("label", { for: "replay-speed", text: "빠르기" }), speedSelect),
      el("div", { class: "toolbar" }, buttons.start, buttons.pause, buttons.resume, buttons.stop),
      messageBox
    );
    loadBundles();
  }

  async function loadBundles() {
    try {
      bundles = (await ZC.api("/api/replay/bundles")).bundles;
    } catch (error) {
      bundles = [];
    }
    ZC.clear(bundleSelect);
    for (const b of bundles) bundleSelect.append(el("option", { value: b.folder, text: (b.name === "." ? "묶음 폴더" : b.name) + " (사진 " + b.photos + "장)" }));
    bundleSelect.append(el("option", { value: "", text: bundles.length ? "폴더 경로를 직접 적기" : "폴더 경로를 적어 주세요" }));
    onBundleChange();
  }

  function onBundleChange() {
    const bundle = selectedBundle();
    folderInput.classList.toggle("hidden", !!bundle);
    importRow.classList.toggle("hidden", !(bundle && bundle.is_scene));
    if (!(bundle && bundle.is_scene)) importBox.checked = false;
  }

  function say(text, cls) {
    ZC.clear(messageBox);
    if (text) messageBox.append(el("div", { class: cls || "note-box", text: text }));
  }

  async function start() {
    const bundle = selectedBundle();
    const folder = bundle ? bundle.folder : folderInput.value.trim();
    if (!folder) return say("사진 묶음을 고르거나 폴더 경로를 적어 주세요.", "error-box");
    try {
      const res = await ZC.api("/api/replay/start", { body: { folder: folder, speed: Number(speedSelect.value), import_scene: importBox.checked } });
      say(res.warnings.join(" "));
    } catch (error) {
      say(error.message, "error-box");
    }
    await ZC.refresh();
  }

  async function act(what) {
    try {
      await ZC.api("/api/replay/" + what, { method: "POST" });
      say("");
    } catch (error) {
      say(error.message, "error-box");
    }
    await ZC.refresh();
  }

  async function onSpeedChange() {
    const source = ZC.state && ZC.state.loop.source;
    if (!source || source.kind !== "replay" || source.finished || ZC.locked()) return;
    try {
      await ZC.api("/api/replay/speed", { body: { speed: Number(speedSelect.value) } });
    } catch (error) {
      say(error.message, "error-box");
    }
    await ZC.refresh();
  }

  function statusText(source) {
    if (source.kind === "none") return "지금은 들어오는 사진이 없습니다. 사진 묶음을 골라 시작해 보세요.";
    if (source.kind !== "replay") return source.label + (source.folder ? ": " + source.folder : "");
    let text = "사진 " + source.total + "장 가운데 " + source.done + "장을 넣었습니다";
    if (source.finished) return text + " · 끝까지 넣었습니다";
    if (source.waiting_setup) return text + " · 기준 사진과 구역을 기다리는 중";
    if (source.paused) return text + " · 일시정지";
    return text + (source.next_at ? " · 다음 사진 " + ZC.fmtTime(source.next_at) : "") + " · " + source.speed + "배";
  }

  ZC.renderReplay = function (state) {
    const box = document.getElementById("replay");
    if (!box) return;
    if (!built) build(box, state);
    const source = state.loop.source;
    const playing = source.kind === "replay" && !source.finished;
    const locked = state.locked;
    if (!opened && playing) {
      opened = true;
      document.getElementById("replay-box").open = true;
    }
    ZC.renderIfChanged(statusBox, [source.kind, source.done, source.total, source.finished, source.paused, source.waiting_setup, source.next_at, source.speed, locked], (node) => {
      if (locked) node.append(el("div", { class: "note-box", text: ZC.LOCKED_TEXT }));
      node.append(el("p", { text: statusText(source) }));
      if (source.kind === "replay") node.append(el("progress", { max: source.total, value: source.done, "aria-label": "재생 진행 정도" }));
    });
    buttons.start.disabled = locked;
    buttons.start.textContent = source.kind === "replay" ? "다시 시작" : "시작";
    buttons.pause.disabled = locked || !playing || source.paused;
    buttons.resume.disabled = locked || !playing || !source.paused;
    buttons.stop.disabled = locked || source.kind !== "replay";
    bundleSelect.disabled = folderInput.disabled = importBox.disabled = locked;
    speedSelect.disabled = locked;
  };
})();
