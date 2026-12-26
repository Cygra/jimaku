"use strict";
const $ = (s, root = document) => root.querySelector(s);
const icons = {
  link: "M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2 M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6",
  plus: "M12 4v16M4 12h16",
  close: "M6 6l12 12M18 6 6 18",
  expand: "M9 4H4v5m11-5h5v5M4 15v5h5m6 0h5v-5",
  shrink: "M4 9h5V4m6 0v5h5M4 15h5v5m6 0v-5h5",
  gear: "M10 2h4l.7 2.5 2.3 1.3 2.5-.5 2 3.4-1.7 2v2.6l1.7 2-2 3.4-2.5-.5-2.3 1.3L14 22h-4l-.7-2.5L7 18.2l-2.5.5-2-3.4 1.7-2v-2.6l-1.7-2 2-3.4 2.5.5 2.3-1.3zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0",
  shield: "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8.5 11.7l2.5 2.5 4.8-5",
  play: "M8 5v14l11-7z",
  folder: "M3 18V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v2M3 19l3-8h16l-3 9H4a1 1 0 0 1-1-1Z",
  more: "M5 12h.3m6.5 0h.3m6.5 0h.3",
  tv: "M7 3l3 4m7-4-3 4M6 7h12a3 3 0 0 1 3 3v8a3 3 0 0 1-3 3H6a3 3 0 0 1-3-3v-8a3 3 0 0 1 3-3Zm3 6v2m6-2v2",
  language: "M3 5h11M8.5 3v2m3 0Q11 13 3 16M5 9q2 4 6 6m1 6 5-12 5 12m-8-4h6",
  wave: "M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4",
  tune: "M3 6h3m4 0h11M3 12h11m4 0h3M3 18h3m4 0h11M6 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0m8 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0m-8 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0",
  down: "M6 9l6 6 6-6",
  left: "M15 5l-7 7 7 7",
  right: "M9 5l7 7-7 7",
  grid: "M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z",
  rows: "M3 5h.1M8 5h13M3 12h.1M8 12h13M3 19h.1M8 19h13",
  up: "M5 15l7-7 7 7",
  check: "M5 12l4 4L19 6",
  trash: "M4 6h16M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
  archive: "M3 4h18v5H3zM5 9v11h14V9M10 13h4",
  send: "M12 15V3M7 8l5-5 5 5M4 14v6h16v-6",
  refresh: "M20 10a8.3 8.3 0 1 0-.5 6M20 4v6h-6",
  spark: "M10 4c1 6 2 7 8 8-6 1-7 2-8 8-1-6-2-7-8-8 6-1 7-2 8-8ZM19 2v5m-2.5-2.5h5M19 17v4m-2-2h4",
  edit: "M14 5l5 5m-15 10 5-1L21 7l-5-5L4 14z",
  film: "M3 5h18v14H3zM7 15h3m3 0h4M7 11h10",
};
const icon = (k) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${k === "more" ? 3 : 1.8}" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[k]}"/></svg>`;
document.querySelectorAll("[data-icon]").forEach((e) => (e.innerHTML = icon(e.dataset.icon)));
const form = $("#job-form"),
  modal = $("#dialog"),
  body = $("#dialog-body");
const labels = {
  ja: "日语原文",
  zh: "简体中文",
  dual: "中日双语",
  band: "独立底栏",
  top: "画面顶部",
  bottom: "画面底部",
  soft: "软字幕",
  doubao: "豆包流式 2.0",
  "doubao-tos": "豆包文件 2.0",
  small: "Whisper Small",
  base: "Whisper Base",
  turbo: "Whisper Turbo",
  queued: "排队中",
  running: "处理中",
  done: "已完成",
  failed: "失败",
  cancelled: "已取消",
  stopping: "取消中",
};
const stages = {
  download: "下载视频",
  extract: "提取音频",
  transcribe: "日语转写",
  translate: "中文翻译",
  style: "生成字幕",
  encode: "导出成片",
};
const files = {
  "final.mp4": "成片 MP4",
  "audio.srt": "日语 SRT",
  "zh.srt": "中文 SRT",
  "audio.ass": "样式 ASS",
  "subtitles.srt": "排版 SRT",
};
const html = (s) =>
  String(s)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
const date = (t) =>
  new Date(t * 1000).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
const clock = (t) =>
  [...(t >= 3600 ? [Math.floor(t / 3600)] : []), Math.floor(t / 60) % 60, Math.floor(t) % 60]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
function elapsed(t) {
  if (t < 0.1) return "不足 0.1 秒";
  const seconds = Math.round(t * 10) / 10;
  if (seconds < 60) return seconds + " 秒";
  const total = Math.round(t);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor(total / 60) % 60;
  return [
    hours && hours + " 小时",
    minutes && minutes + " 分",
    total % 60 && (total % 60) + " 秒",
  ].filter(Boolean).join(" ");
}
const url = (j) => "/api/jobs/" + j.id,
  file = (j, f) => url(j) + "/files/" + f;
const active = (j) => ["queued", "running", "stopping"].includes(j.status);
const publishing = (j) =>
  ["waiting", "checking", "uploading_cover", "uploading", "merging", "submitting"].includes(j.bilibili?.state) ||
  j.bilibili?.season_state === "adding" || !!j.bilibili?.deleting;
const publicationLabel = (b) => b.deleting ? "正在删除稿件" : b.season_state === "adding" ? "正在加入合集" :
  ({
    draft: "本地草稿",
    armed: "等待导出后投稿",
    waiting: "等待上传", checking: "投稿预检中",
    uploading_cover: "上传封面中",
    uploading: b.percent == null ? "正在上传成片" : "上传中 " + b.percent + "%",
    merging: b.provider === "biliup" ? "核对上传结果" : "合并分片中",
    deleted: "稿件已删除",
    submitting: "提交中",
    submitted: "已提交",
    unknown: "提交结果未知",
    failed: "投稿失败",
  })[b.state];
const title = (j) => html(j.title || j.url);
let jobs = [],
  filter = "current",
  timer,
  health,
  refreshId = 0;
function toast(text) {
  const node = $("#toast");
  (modal.open ? modal : document.body).append(node);
  node.textContent = text;
  node.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => (node.hidden = true), 3800);
}
async function api(path, method = "GET", data) {
  let r;
  const image = data instanceof File;
  try {
    r = await fetch(path, {
      method,
      headers: { "X-Jimaku": "1", "Content-Type": image ? data.type : "application/json" },
      body: image ? data : JSON.stringify(data),
    });
  } catch {
    throw Error("无法连接本地服务，请检查 ./start.sh 是否在运行。");
  }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}));
    throw Error(
      typeof d.detail === "string"
        ? d.detail
        : method === "POST" && path === "/api/jobs"
          ? "请粘贴单个有效的 YouTube 视频链接。"
          : "操作失败，请检查输入后重试。",
    );
  }
  return r.json();
}
function modelInfo(model, seconds) {
  const tos = model === "doubao-tos";
  if (!tos && model !== "doubao") return "Whisper 在本机转写。";
  if (health && !health.doubao_key)
    return "请在 .env 配置 DOUBAO_API_KEY 或改用 Whisper。豆包会上传音轨并按时长计费。";
  if (tos && health && !health.tos)
    return "文件版需要私有 TOS 桶。点右上角查看配置，或选豆包流式版。";
  const price = tos ? 0.8 : 1;
  const fee = seconds
    ? "本片按量价约 ¥" + (seconds * price / 3600).toFixed(3)
    : "按量价约 ¥" + (price / 60).toFixed(4) + "/分钟";
  return tos
    ? "音轨将暂存至火山 TOS，识别后删除。" + fee + "，TOS 另计。"
    : "音轨发往火山引擎。" + fee + "。";
}
function previewRatio(resolution = "") {
  const select = $("#preview-ratio"), source = $("#source-ratio");
  // A polling refresh must not undo a manual selection for the same source.
  if (source.dataset.resolution !== resolution) {
    source.dataset.resolution = resolution;
    const dimensions = /^([1-9]\d*)\s*[×x]\s*([1-9]\d*)$/.exec(resolution);
    source.hidden = !dimensions;
    if (dimensions) {
      source.value = dimensions[1] + ":" + dimensions[2];
      source.textContent = "原片 " + dimensions[1] + "×" + dimensions[2];
    }
    select.value = source.hidden ? "16:9" : source.value;
  }
  const [w, h] = select.value.split(":").map(Number);
  const stage = $("#preview-stage");
  stage.style.setProperty("--source-height", h / w);
  stage.classList.toggle("tall", h > w);
}
function matchSource() {
  const raw = $("#url").value.trim();
  let id;
  try {
    const u = new URL(raw.includes("://") ? raw : "https://" + raw);
    const path = u.pathname.replace(/\/+$/, "");
    if (u.hostname === "youtu.be") id = path.slice(1);
    else if (["www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"].includes(u.hostname)) {
      if (path === "/watch") id = u.searchParams.get("v");
      else if (/^\/(shorts|embed|live)\//.test(path)) id = path.split("/")[2];
    }
  } catch {
    /* Incomplete input. The backend validates submitted URLs. */
  }
  const known = jobs.filter((j) => id && j.url.endsWith("v=" + id));
  const matches = known.filter((j) => j.reusable);
  const cached = matches.find((j) => j.model === $("#model").value && j.has_transcript);
  const source = cached || matches[0];
  previewRatio(source?.resolution || known.find((j) => j.resolution)?.resolution);
  const box = $("#reuse");
  box.disabled = !source;
  box.parentElement.hidden = !source;
  if (source) {
    if (box.dataset.video !== id) box.checked = true;
    box.dataset.video = id;
    box.value = source.id;
    $("#reuse-tip").textContent =
      "复用 " +
      date(source.created) +
      " 的本地源片" +
      (cached ? "及原始字幕，跳过转写" : "，重新转写") +
      "。取消勾选可重新下载。";
  }
  const asr = cached && box.checked
    ? "复用本机字幕，不上传音频，无转写费用。"
    : modelInfo($("#model").value, box.checked && source?.duration);
  const translation = $("#language").value === "ja"
    ? "不调用翻译。"
    : health && !health.key
      ? "未配置 DeepSeek 密钥，转写后将暂停。"
      : "日语文本交给 DeepSeek 翻译。";
  form.classList.toggle("has-source", !!raw);
  const hint = $("#privacy");
  if (hint.textContent !== asr + translation) hint.textContent = asr + translation;
}
$("#url").oninput = matchSource;
function profileHelp(position, encoding) {
  if (position === "soft") return "H.264 视频直接封装，其他格式按所选方式转码。";
  return {
    fast: "快速采用 x264，保留画面细节，CPU 占用和文件体积通常较大。",
    hardware: "优先使用 VideoToolbox，降低 CPU 占用和文件体积。",
    quality: "使用 x264 高画质预设，优先保留细节，导出用时较长。",
  }[encoding];
}
function preview() {
  matchSource();
  const lang = $("#language").value,
    pos = $("#position").value;
  $("#language-name").textContent = labels[lang];
  $("#model-name").textContent = labels[$("#model").value];
  $("#size").disabled = pos === "soft";
  const style = [
    {band: "底栏", bottom: "底部", top: "顶部", soft: "软字幕"}[pos],
    pos !== "soft" && $("#size").selectedOptions[0].textContent,
    $("#encoding").selectedOptions[0].textContent,
  ].filter(Boolean).join(" · ");
  $("#style-name").textContent = style;
  $("#open-options").setAttribute("aria-label", "字幕设置 · " + style);
  $("#profile-info").textContent = profileHelp(pos, $("#encoding").value);
  $("#preview").className = [pos, $("#size").value, lang].join(" ");
  $("#example").textContent = {
    band: "独立底栏保留原画面，不遮挡视频内容",
    bottom: "字幕叠加在画面底部，保留原始比例",
    top: "字幕叠加在画面顶部，避开底部文字",
    soft: "播放器决定样式，可关闭。H.264 无需重编码",
  }[pos];
}
form.onchange = preview;
form.onsubmit = async (e) => {
  e.preventDefault();
  $("#submit").disabled = true;
  try {
    await api("/api/jobs", "POST", Object.fromEntries(new FormData(form)));
    $("#url").value = "";
    $("#search").value = "";
    choose("current");
    await refresh();
    $("#list").scrollTo({left: 0});
    toast("任务已加入队列");
  } catch (e) {
    toast(e.message);
  } finally {
    $("#submit").disabled = false;
  }
};
function choose(value) {
  filter = value;
  document.querySelectorAll("[data-filter]").forEach((b) => {
    b.classList.toggle("chosen", b.dataset.filter === value);
    b.setAttribute("aria-pressed", b.dataset.filter === value);
  });
  draw();
  if (library()) reveal(taskList);
}
$("#tabs").onclick = (e) => {
  const tab = e.target.closest("[data-filter]");
  if (tab && filter !== tab.dataset.filter) choose(tab.dataset.filter);
};
$("#search").oninput = () => draw();
function speedText(transfer) {
  return transfer?.bps > 0 && Date.now() / 1000 - transfer.at < 5
    ? " · " + bytes(transfer.bps).replace(" ", "\u00a0") + "/s" : "";
}
function progressValue(j, k, percent) {
  if (k === "transcribe" && j.model === "doubao-tos") {
    const sent = j.transfers?.[k]?.percent;
    return sent == null ? "" : `value="${sent}"`;
  }
  return `value="${percent}"`;
}
function stageProgress(j, k, percent) {
  const transfer = j.transfers?.[k];
  if (k === "transcribe" && j.model === "doubao-tos") {
    if (percent >= 95) return "清理临时音频";
    if (percent >= 50) return "云端识别中";
    if (percent >= 30) return "等待云端结果";
    if (percent >= 20) return "提交识别任务";
    const sent = transfer?.percent != null ? " " + transfer.percent + "%" : "";
    return "上传音轨至 TOS" + sent + speedText(transfer);
  }
  return percent + "%" + speedText(transfer);
}
function encodeEstimate(j) {
  const left = Math.ceil(j.encode_eta - Date.now() / 1000);
  if (left > 0) return `预计还须 ${Math.floor(left / 60)} 分 ${left % 60} 秒`;
  return j.active.encode >= 99 ? "正在收尾" : "估算中";
}
function stageStatus(j, k) {
  if (j.reused?.includes(k)) return "已复用";
  if (k === "encode" && j.status === "running" && j.active?.encode !== undefined)
    return `${j.active.encode}% · <span class="encode-eta">${encodeEstimate(j)}</span>`;
  if (j.active?.[k] !== undefined) return "进行中 · " + stageProgress(j, k, j.active[k]);
  if (k in j.times) return j.intervals && !j.intervals[k] ? "已复用" : elapsed(j.times[k]);
  return k === j.stage ? j.percent + "%" : "—";
}
function badge(j) {
  if (j.status === "running" && j.stage) {
    const steps = Object.keys(j.active || {}).length ? j.active : {[j.stage]: j.percent};
    return Object.entries(steps).map(([k, v]) => {
      const tos = k === "transcribe" && j.model === "doubao-tos";
      return `<span class="badge running">${tos ? "" : stages[k] + " "}${stageProgress(j, k, v)}</span>`;
    }).join(" ");
  }
  return `<span class="badge ${j.status}">${labels[j.status]}</span>`;
}
function draw() {
  matchSource();
  if (currentJobId()) drawDetail();
  else if (location.hash !== "#seasons") renderTasks();
  const manual = $("#manual-post", body);
  if (manual) {
    const current = jobs.find((j) => j.id === manual.dataset.job);
    if (current) {
      updateExportLinks(manual, current);
      manual.closest("form").updateJob?.(current);
    }
  }
}
function reveal(element) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  element.animate(
    [{ opacity: .35, transform: "translateY(7px)" }, { opacity: 1, transform: "none" }],
    { duration: 260, easing: "cubic-bezier(.22,.76,.24,1)" },
  );
}
function openModal(heading, content) {
  const updating = modal.open && $("#heading").textContent === heading;
  const scroll = updating ? modal.scrollTop : 0;
  $("#heading").textContent = heading;
  body.innerHTML = content;
  if (!modal.open) modal.showModal();
  else if (!updating) reveal(body);
  modal.scrollTop = scroll;
}
$("#close").onclick = () => modal.close();
modal.onclose = () => {
  body.replaceChildren();
  body.dataset.version = "";
};
function player(j) {
  const track =
    j.position === "soft"
      ? `<track default kind="subtitles" label="${labels[j.language]}" srclang="${j.language === "ja" ? "ja" : "zh"}" src="${url(j)}/subtitles.vtt?v=${j.ended}">`
      : "";
  const poster = j.poster ? `poster="${url(j)}/poster"` : "";
  return `<video controls controlslist="nodownload" playsinline preload="metadata" ${poster} src="${file(j, "final.mp4")}?v=${j.ended}">${track}</video>`;
}
async function showInFinder(button, endpoint) {
  button.disabled = true;
  try {
    await api(endpoint, "POST");
    toast("已在 Finder 中显示");
  } catch (e) {
    toast(e.message);
  } finally {
    button.disabled = false;
  }
}
async function editor(j) {
  const items = await api(url(j) + "/lines");
  if (currentJobId() !== j.id) return;
  openModal(
    "校对与重新导出",
    `<div class="editor">
    <div class="edit-preview">
    ${j.files.includes("final.mp4") ? player(j) : ""}
    <div class="edit-style">
    <label>字幕位置<select id="edit-position">${$("#position").innerHTML}</select></label>
    <label>字号<select id="edit-size">${$("#size").innerHTML}</select></label>
    <label>视频编码<select id="edit-encoding">${$("#encoding").innerHTML}</select></label></div>
    <p class="profile" id="edit-info"></p>
    <p class="sub">清空同一句的所有文本可移除该句。手动修改和重新导出不调用 DeepSeek。导出成功后替换原成片。</p>
    <section id="proofread">
      <div class="proof-head">
        <button id="proof-run" type="button">智能校对</button>
        <span id="proof-status" role="status">预览修改前后，勾选后采用</span>
      </div>
      <p class="sub">点击校对会将视频标题、本机已缓存的简介和当前字幕分批发给 DeepSeek，消耗 API 余额。建议仅写入编辑框，保存前请核对原片。</p>
      <div class="proof-head" id="proof-tools" hidden>
        <label><input type="checkbox" id="proof-all"> 全选</label>
        <button id="proof-undo" class="plain" hidden>撤销上次采用</button>
        <button id="proof-apply" class="primary" disabled>采用所选</button>
      </div>
      <div id="proof-list"></div>
    </section>
    </div>
    <div class="lines" aria-label="逐句校对">${items
      .map(
        (
          c,
          i,
        ) => `<div class="line"><button class="plain" data-seek="${c.start}">${clock(c.start / 1000)}</button>
      <textarea maxlength="1000" aria-label="日语 ${i + 1}" lang="ja" data-lang="ja">${html(c.ja)}</textarea>
      ${j.language !== "ja" ? `<textarea maxlength="1000" aria-label="中文 ${i + 1}" data-lang="zh">${html(c.zh)}</textarea>` : ""}</div>`,
      )
      .join("")}</div>
    <div class="controls"><button id="back">返回</button><button class="primary" id="rebuild">保存并重新导出</button></div></div>`,
  );
  const pos = $("#edit-position"),
    size = $("#edit-size");
  pos.value = j.position;
  size.value = j.size;
  const encoding = $("#edit-encoding");
  encoding.value = j.encoding || "hardware";
  pos.onchange = encoding.onchange = () => {
    size.disabled = pos.value === "soft";
    $("#edit-info").textContent = profileHelp(pos.value, encoding.value);
  };
  pos.onchange();
  proofreader(j, items, Array.from(body.querySelectorAll(".line")));
  $("#back").onclick = () => modal.close();
  $("#rebuild").onclick = async (e) => {
    const lines = Array.from(document.querySelectorAll(".line"), (el) => ({
      ja: $('[data-lang="ja"]', el).value,
      zh: $('[data-lang="zh"]', el)?.value || "",
    }));
    e.target.disabled = true;
    try {
      await api(url(j) + "/render", "POST", {
        lines,
        position: pos.value,
        size: size.value,
        encoding: encoding.value,
      });
      modal.close();
      choose("current");
      await refresh();
      toast("已加入导出队列");
    } catch (e) {
      toast(e.message);
    } finally {
      e.target.disabled = false;
    }
  };
}
document.addEventListener("click", async (e) => {
  const seek = e.target.closest("[data-seek]");
  if (seek && $("video", body)) $("video", body).currentTime = Number(seek.dataset.seek) / 1000;
  const action = e.target.closest("[data-op]");
  if (!action) return;
  const op = action.dataset.op,
    j = jobs.find((item) => item.id === action.closest("[data-id]").dataset.id);
  if (!j) return;
  try {
    if (op === "view" || op === "play") {
      history.pushState(null, "", "#job/" + j.id);
      navigate();
      if (op === "play") $("#job-page video")?.play().catch(() => toast("请点击播放器开始播放"));
      return;
    }
    if (op === "model") {
      await api(url(j) + "/model", "POST", { model: $("#next-model").value });
      await refresh();
      return toast("转写模型已保存，任务尚未启动");
    }
    if (op === "storage") return await storageDialog(j);
    if (op === "reveal") return await showInFinder(action, url(j) + "/reveal?filename=" + encodeURIComponent(action.dataset.file));
    if (op === "delete-remote") return deleteDialog(j);
    if (op === "edit" || op === "bilibili") {
      $("#job-page video")?.pause();
      action.disabled = true;
      action.setAttribute("aria-busy", "true");
      try {
        return op === "edit" ? await editor(j) : await publicationEditor(j);
      } finally {
        action.disabled = false;
        action.removeAttribute("aria-busy");
      }
    }
    if (op === "join-season") {
      const b = j.bilibili;
      if (!confirm(`确认将 ${b.bvid || "av" + b.aid} 加入「${targetLabel(b.draft.season)}」？\nUID ${b.uid}，不会重复投稿。`)) return;
      action.disabled = true;
      try {
        await api(url(j) + "/bilibili/season", "POST");
        await refresh();
        toast("已核对稿件在目标小节中");
      } finally {
        action.disabled = false;
      }
      return;
    }
    if (op === "review") return await queryReview(j);
    if (op === "disarm") {
      await api(url(j) + "/bilibili/disarm", "POST");
      return await refresh();
    }
    if (!["cancel", "retry"].includes(op)) return;
    await api(url(j) + "/" + op, "POST");
    modal.close();
    if (op === "retry") choose("current");
    await refresh();
  } catch (e) {
    toast(e.message);
  }
});
async function status() {
  const btn = $("#status");
  try {
    health = await api("/api/status");
    const ok = !health.missing.length;
    btn.className = "plain system " + (ok ? "online" : "warn");
    $("span", btn).textContent = ok ? "本机在线" : "缺少依赖";
    $("#space").textContent = `本机可用空间 ${health.free} GB`;
    preview();
  } catch {
    btn.className = "plain system warn";
    $("span", btn).textContent = "连接已断开";
    health = null;
  }
}
$("#status").onclick = async () => {
  await status();
  if (!health) return toast("请在项目目录执行 ./start.sh 启动服务");
  openModal(
    "本机环境",
    `<ul class="timeline">
    <li>本地依赖<span>${health.missing.length ? html(health.missing.join(", ")) + " 未安装" : "已就绪"}</span></li>
    <li>火山豆包 2.0 密钥<span>${health.doubao_key ? "已配置" : "未配置"}</span></li>
    <li>文件版 TOS 配置<span>${health.tos ? "已配置" : "未配置"}</span></li>
    <li>Whisper 引擎<span>${health.native ? "本机优化版" : "系统版"} whisper.cpp</span></li>
    <li>DeepSeek 密钥<span>${health.key ? "已配置" : "未配置"}</span></li>
    <li>本机可用空间<span>${health.free} GB</span></li>
    <li>任务目录<span>项目下的 data/</span></li></ul>
    <p class="sub">在火山引擎<a href="https://console.volcengine.com/speech/new/setting/activate?projectName=default" target="_blank" rel="noreferrer">开通录音文件识别 2.0 ↗</a>，再将<a href="https://console.volcengine.com/speech/new/setting/apikeys?projectName=default" target="_blank" rel="noreferrer">豆包语音 API Key ↗</a> 填入本机 .env 的 DOUBAO_API_KEY。流式版需开通流式语音识别 2.0 小时版。</p>
    <p class="sub">默认文件版需按 .env.example 填写 TOS_BUCKET、TOS_REGION、TOS_ACCESS_KEY_ID 和 TOS_SECRET_ACCESS_KEY。仅授权私有桶的 jimaku/tmp-audio/ 目录，建议设置一天过期。配置在下次调用时生效，权限以实际请求为准。</p>`,
  );
};
async function refresh() {
  const seq = ++refreshId;
  const result = await api("/api/jobs");
  if (seq === refreshId) {
    jobs = result;
    $("#list").setAttribute("aria-busy", "false");
    draw();
  }
}
async function poll() {
  try {
    await refresh();
    if (!health) await status();
  } catch {
    await status();
  }
  setTimeout(poll, jobs.some((j) => active(j) || publishing(j)) ? 1000 : 4000);
}


$("#bili-account-button").onclick = showBiliupAccount;
