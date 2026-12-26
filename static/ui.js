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
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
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
  test: "M9 3h6m-5 0v6L4 19q-1 2 2 2h12q3 0 2-2L14 9V3M7 14h10",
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
  filter = "all",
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
    choose("all");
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
  if (e.target.dataset.filter) choose(e.target.dataset.filter);
};
$("#search").oninput = () => draw();
function stageProgress(j, k, percent) {
  if (k === "transcribe" && j.model === "doubao-tos") {
    if (percent >= 95) return "清理临时音频";
    if (percent >= 50) return "云端识别中";
    if (percent >= 30) return "等待云端结果";
    if (percent >= 20) return "提交识别任务";
    return "上传音轨至 TOS";
  }
  return percent + "%";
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
  if (j.status === "running" && Object.keys(j.active || {}).length > 1) {
    return Object.entries(j.active)
      .map(([k, v]) => `<span class="badge running">${stages[k]} ${stageProgress(j, k, v)}</span>`)
      .join(" ");
  }
  const label =
    j.status === "running" && j.stage ? stages[j.stage] + " " + stageProgress(j, j.stage, j.percent) : labels[j.status];
  return `<span class="badge ${j.status}">${label}</span>`;
}
function draw() {
  matchSource();
  if (currentJobId()) drawDetail();
  else if (location.hash !== "#seasons") renderTasks();
  const manual = $("#manual-post", body);
  if (manual) {
    const current = jobs.find((j) => j.id === manual.dataset.job);
    if (current) updateExportLinks(manual, current);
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
  return `<video controls playsinline preload="metadata" ${poster} src="${file(j, "final.mp4")}?inline=true&v=${j.ended}">${track}</video>`;
}
function coverPicker(form, endpoint, initial, change) {
  const picker = $("#cover-file", form),
    choose = $("#cover-choose", form),
    reset = $("#cover-reset", form),
    preview = $("#cover-preview", form),
    status = $("#cover-status", form);
  let version = 0,
    selected = null;
  async function load(key, file) {
    // A slow YouTube request must never replace a later choice.
    const current = ++version;
    change(key, false);
    choose.disabled = !!file;
    reset.hidden = true;
    preview.replaceChildren();
    status.classList.remove("danger");
    status.textContent = key === "youtube" ? "正在获取 YouTube 高清封面…" : "正在检查图片…";
    try {
      if (file) {
        if (file.size > 5000000) throw Error("封面不能超过 5 MB。");
        key = (await api(endpoint + "/cover/custom", "POST", file)).cover;
      } else if (key === "youtube") {
        await api(endpoint + "/cover/youtube", "POST");
      }
      if (current !== version || !form.isConnected) return;
      const image = new Image();
      image.alt = "投稿封面预览";
      image.src = endpoint + "/cover/" + key;
      await image.decode().catch(() => {
        throw Error("无法预览封面，请重新选择。");
      });
      if (current !== version || !form.isConnected) return;
      preview.replaceChildren(image);
      const source = key === "youtube" ? "YouTube 原图" : "自定义图片";
      status.textContent = `${source} · ${image.naturalWidth} × ${image.naturalHeight}`;
      reset.textContent = "恢复 YouTube 封面";
      reset.hidden = key === "youtube";
      reset.onclick = () => load("youtube");
      selected = key;
      change(key, true);
    } catch (e) {
      if (current !== version || !form.isConnected) return;
      status.textContent = e.message;
      status.classList.add("danger");
      const restore = !key && selected ? selected : "youtube";
      reset.textContent =
        restore !== "youtube" ? "恢复上次选择" : key === "youtube" ? "重新获取" : "使用 YouTube 封面";
      reset.onclick = () => load(restore);
      reset.hidden = false;
    } finally {
      if (current === version) choose.disabled = false;
    }
  }
  choose.onclick = () => picker.click();
  picker.onchange = () => {
    const file = picker.files[0];
    picker.value = "";
    if (file) load(null, file);
  };
  load(initial || "youtube");
}

async function publicationEditor(j, demo = null) {
  const endpoint = url(j) + "/bilibili";
  const info = await api(endpoint);
  const configured = !demo && info.configured, media = info.media;
  if (currentJobId() !== j.id || demo !== simulation) return;
  const draft = demo ? demo.draft : j.bilibili?.draft || {};
  const auto = ["queued", "running"].includes(j.status);
  const personal = !configured || info.biliup?.saved || !!draft.season;
  const movie = media || info.personal_media || (demo && {size: demo.total, width: 1920, height: 1080, duration: j.duration || 60});
  const summary = demo && !j.export_size ? "模拟使用示例成片 · 64 MiB" : movie
    ? `MP4 · ${movie.width} × ${movie.height} · ${clock(movie.duration)} · ${(movie.size / 1024 ** 2).toFixed(1)} MiB`
    : auto ? "自动投稿仅对本次导出生效。导出失败、取消或重启服务后需重新安排。" : "";
  openModal(
    demo ? "模拟投稿 · Debug" : "B 站投稿",
    `<form id="bili-form">
      ${demo ? simulationOptions(demo) : ""}
      <div class="info">${summary}<span id="upload-method"></span></div>
      ${configured ? `<label>投稿账号<select name="provider">
        <option value="biliup" ${personal ? "selected" : ""}>个人账号 · biliup</option>
        <option value="official" ${personal ? "" : "selected"}>开放平台 · 已配置凭证</option>
      </select></label>` : ""}
      <div class="writing-panel bili-account" ${personal ? "" : "hidden"}></div>
      <div class="error" id="media-error" hidden></div>
      ${(movie?.soft ?? (j.position === "soft")) ? '<p class="error">成片使用软字幕，平台转码后字幕可能丢失。建议先重新导出硬字幕。</p>' : ""}
      <details id="manual-post" class="writing-panel" data-job="${j.id}" ${configured || info.biliup?.saved ? "" : "open"}>
        <summary>手动投稿</summary>
        <p class="sub">复制下方表单的当前内容，简介包含已启用的模板。在创作中心登录、选择文件并确认投稿。无需 API 授权。</p>
        <div class="manual-actions">
          <button type="button" data-copy="title">复制标题</button>
          <button type="button" data-copy="tag">复制标签</button>
          <button type="button" data-copy="desc">复制简介</button>
          <button type="button" data-copy="url">复制来源</button>
        </div>
        <div class="manual-actions">
          <a class="btn" id="manual-cover" download hidden>下载封面</a>
          <span class="sub" id="manual-wait">导出后可取用成片</span>
          ${info.finder ? '<button type="button" id="manual-reveal" hidden>在 Finder 中显示成片</button>' : ""}
          <a class="btn" id="manual-file" href="${file(j, "final.mp4")}" download hidden>下载成片</a>
          <a id="creator" href="https://member.bilibili.com/platform/upload/video/frame" rel="noopener noreferrer" target="_blank">打开 B 站创作中心 ↗</a>
        </div>
        <textarea id="manual-text" aria-label="手动复制文本" rows="3" readonly hidden></textarea>
      </details>
      <div class="writing-field">
        <div class="writing-row">
          <label for="bili-title">稿件标题</label>
          <button type="button" class="plain" id="suggest-copy">DeepSeek 生成标题和标签</button>
        </div>
        <span class="input"><input id="bili-title" name="title" maxlength="79" placeholder="${j.title.length > 79 ? "原视频标题过长，请缩短至 79 字以内" : "最多 79 字"}" value="${html(draft.title || (j.title.length <= 79 ? j.title : ""))}"></span>
        <div id="title-options" class="writing-options"></div>
        <div class="sub">点击生成或翻译会将原视频文案发给 DeepSeek，消耗 API 余额。标题单选，标签可多选。</div>
        <div id="suggest-status" role="status"></div>
      </div>
      <div class="cover-picker">
        <div id="cover-preview"></div>
        <div>
          <div>视频封面 <span id="cover-status" role="status"></span></div>
          <div class="cover-actions">
            <input id="cover-file" type="file" accept="image/jpeg,image/png" hidden>
            <button id="cover-choose" type="button">上传图片</button>
            <button id="cover-reset" type="button" class="plain" hidden>恢复 YouTube 封面</button>
          </div>
          <div class="sub">JPEG 或 PNG，至少 960 × 600，最大 5 MB</div>
        </div>
      </div>
      <div class="edit-style">
        <label>创作类型<select name="copyright"><option value="2">转载</option><option value="1">原创</option></select></label>
        <label id="zone">二级分区<span class="input"><input type="number" name="tid" min="1" placeholder="登录后选择，或先填 ID" value="${draft.tid ?? ""}"></span></label>
      </div>
      <div id="source-link" class="sub">转载来源 · ${html(j.url)}</div>
      <div id="season-picker" hidden></div>
      <label id="only-self"><input type="checkbox" name="only_self" ${draft.only_self ? "checked" : ""}> 仅自己可见</label>
      <label id="no-reprint" hidden><input type="checkbox" name="no_reprint" ${draft.no_reprint ? "checked" : ""}> 禁止他人转载</label>
      <label>视频标签<span class="input"><input name="tag" maxlength="199" placeholder="多个标签用逗号分隔" value="${html(draft.tag || "")}"></span></label>
      <div id="tag-options" class="writing-options"></div>
      <div class="writing-field">
        <div class="writing-row">
          <label for="bili-desc">简介（选填）</label>
          <button type="button" class="plain" id="show-source" aria-expanded="false" aria-controls="source-panel">原视频简介</button>
          <button type="button" class="plain" id="translate-desc">DeepSeek 翻译</button>
        </div>
        <div id="source-panel" class="writing-panel" hidden>
          <div class="writing-row">
            <strong>YouTube 原文</strong>
            <button type="button" class="plain" id="refetch-source">重新获取</button>
            <button type="button" class="plain" id="use-source">使用原文</button>
          </div>
          <div class="writing-text" id="original-desc"></div>
          <div id="translated-block" hidden>
            <div class="writing-row">
              <strong>中文译文</strong>
              <button type="button" class="plain" id="use-translation">使用译文</button>
            </div>
            <div class="writing-text" id="translated-desc"></div>
          </div>
          <div id="source-status" role="status"></div>
        </div>
        <div class="writing-panel intro">
          <div class="writing-row">
            <label><input id="include-template" type="checkbox" aria-controls="template-panel"> 在正文前加一段固定说明</label>
            <button type="button" class="plain" id="show-template" aria-expanded="false" aria-controls="template-panel">编辑开头</button>
          </div>
          <div class="sub">适合放频道介绍或字幕说明。勾选后，开头和正文之间会空一行。</div>
          <div id="template-panel" hidden>
            <textarea name="desc_prefix" aria-label="简介开头" rows="2" maxlength="249" placeholder="例如：本期提供中日双语字幕，欢迎留言指正。"></textarea>
            <div class="writing-row">
              <button type="button" id="load-template">恢复默认开头</button>
              <button type="button" id="save-template">设为新稿件默认开头</button>
              <button type="button" id="clear-template" class="plain">清除默认</button>
            </div>
            <div class="sub" id="default-note"></div>
          </div>
        </div>
        <label for="bili-desc" class="body-label">正文</label>
        <textarea id="bili-desc" name="desc" rows="3" placeholder="写点关于这期视频的内容，或使用原文、译文">${html(draft.desc || "")}</textarea>
        <div class="writing-row preview-heading"><strong>发布时的完整简介</strong><span class="sub" id="desc-count" role="status"></span></div>
        <div id="prefix-preview" class="writing-text"></div>
      </div>
      <p class="sub" id="publish-note"></p>
      <div class="controls">
        <button id="back" type="button">返回</button>
        <button type="submit">保存本地草稿</button>
        <button type="button" id="precheck" hidden>仅预检</button>
        <button type="button" id="publish" disabled>${auto ? "导出后自动投稿" : "上传并投稿"}</button>
      </div>
    </form>`,
  );
  const form = $("#bili-form"),
    fields = form.elements,
    send = $("#publish"),
    check = $("#precheck"),
    accountPanel = $(".bili-account", form);
  const descriptionPrefix = writingTools(form, endpoint, info, demo ? draft : j.bilibili?.draft, demo);
  if (!demo) manualPosting(form, j, endpoint, descriptionPrefix);
  fields.copyright.value = draft.copyright || 2;
  fields.copyright.onchange = () => {
    $("#source-link").hidden = fields.copyright.value !== "2";
    $('[data-copy="url"]', form).hidden = fields.copyright.value !== "2";
    $("#no-reprint").hidden = fields.copyright.value !== "1";
  };
  fields.copyright.onchange();
  const back = () => modal.close();
  $("#back").onclick = back;
  let saving = false, account = null, zonesLoaded = false, zoneVersion = 0,
    cover,
    coverReady;
  const provider = () => fields.provider?.value || "biliup";
  const personalChannel = () => provider() === "biliup";
  const picker = seasonPicker($("#season-picker", form), draft.season, updateButtons, endpoint, demo);
  function updateButtons() {
    const ready = zonesLoaded && (auto || (j.status === "done" && (personalChannel() ? movie : media)));
    const save = $('button[type="submit"]', form);
    save.disabled = saving || !cover;
    save.classList.toggle("primary", !ready);
    send.classList.toggle("primary", !!ready);
    send.disabled = saving || !ready || !coverReady || (personalChannel() && !picker.ready());
    check.hidden = !personalChannel() || !account || auto;
    check.disabled = send.disabled;
    if (fields.provider) fields.provider.disabled = saving;
    $("#publish-note", form).textContent = demo ? "模拟账号 · 仅在当前页面演练，不会向 B 站发送任何内容。" : ready
      ? (check.hidden ? "" : "仅预检不会上传文件。") + "请确认有权发布此内容，投稿会将封面、成片和稿件信息发给 B 站审核。"
      : "保存草稿只写入本机。手动投稿请在创作中心选择分区。";
  }
  const selectedCover = (key, loaded) => {
    cover = key;
    coverReady = loaded;
    const link = $("#manual-cover", form);
    link.hidden = !loaded;
    if (loaded) link.href = endpoint + "/cover/" + key + "?download=true";
    else link.removeAttribute("href");
    updateButtons();
  };
  if (demo) {
    setupSimulationForm(form, j, selectedCover);
    account = demo.account;
  } else coverPicker(form, endpoint, draft.cover, selectedCover);
  async function submit(publish, preview = false) {
    if (saving || !cover || (publish && send.disabled) || !form.reportValidity()) return;
    const data = {
      cover,
      season: personalChannel() ? picker.value() : null,
      title: fields.title.value.trim(),
      copyright: Number(fields.copyright.value),
      only_self: personalChannel() && fields.only_self.checked,
      no_reprint: fields.copyright.value === "1" && fields.no_reprint.checked,
      tid: fields.tid.disabled ? draft.tid : Number(fields.tid.value) || null,
      tag: fields.tag.value,
      desc: fields.desc.value,
      desc_prefix: descriptionPrefix(),
    };
    if (publish && (!data.title || !data.tid || !data.tag.trim()))
      return toast("请填写标题、标签并选择二级分区。");
    if (demo) return simulateAction(demo, form, data, publish, preview);
    const target = personalChannel() ? "UID " + account?.uid : "开放平台账号";
    const destination = data.season ? "\n投稿后尝试加入合集 · " + targetLabel(data.season) : "";
    if (publish && !preview && !confirm(`确认使用 ${target} ${auto ? "在本次导出后自动投稿" : "上传并提交审核"}？\n《${data.title}》${data.only_self ? " · 仅自己可见" : ""}${destination}`)) return;
    saving = true;
    updateButtons();
    const channel = personalChannel() ? "&provider=biliup&uid=" + account?.uid : "&provider=official";
    const op = preview ? `/precheck?uid=${account.uid}&queued=${j.queued}` :
      publish ? `/publish?mode=${auto ? "after_export" : "now"}&queued=${j.queued}${channel}` : "/draft";
    try {
      await api(endpoint + op, "POST", data);
      if (preview) return toast(data.season ? "账号、分区、成片及合集小节预检通过，未上传文件" : "账号、分区和成片预检通过，未上传文件");
      await refresh();
      if (form.isConnected) {
        back();
        toast(publish ? (auto ? "已安排本次导出后投稿" : "已加入投稿队列") : "草稿已保存到本机");
      }
    } catch (e) {
      toast(e.message);
    } finally {
      saving = false;
      updateButtons();
    }
  }
  form.onsubmit = (e) => {
    e.preventDefault();
    submit(false);
  };
  send.onclick = () => submit(true);
  check.onclick = () => submit(true, true);
  async function loadZones() {
    const version = ++zoneVersion;
    const cli = personalChannel();
    const tid = fields.tid.value;
    zonesLoaded = false;
    const zone = $("#zone", form);
    accountPanel.hidden = !cli;
    $("#only-self", form).hidden = !cli;
    picker.reset(cli);
    $("#upload-method", form).textContent = cli || !media ? "" :
      media.utype === "1" ? "整文件上传" : "分 " + media.parts + " 片上传";
    const error = $("#media-error", form);
    error.hidden = !info.error || (cli && !!movie);
    error.textContent = info.error || "";
    zone.innerHTML = '二级分区<span class="input"><input type="number" name="tid" min="1" placeholder="登录后选择，或先填 ID"></span>';
    fields.tid.value = tid;
    updateButtons();
    if (cli && !account) return;
    fields.tid.disabled = true;
    fields.tid.placeholder = "正在获取分区…";
    let loaded = false;
    try {
      const query = cli ? "?provider=biliup&uid=" + account.uid : "";
      const categories = demo ? demo.categories : await api("/api/bilibili/categories" + query, "POST");
      if (!form.isConnected || version !== zoneVersion) return;
      if (!categories.length) throw Error("暂无可用分区，请稍后重试。");
      zone.innerHTML = '二级分区<select name="tid"><option value="">请选择分区</option></select>';
      for (const item of categories) fields.tid.add(new Option(item.label, item.tid));
      fields.tid.value = tid;
      loaded = true;
    } catch (e) {
      if (!form.isConnected || version !== zoneVersion) return;
      fields.tid.disabled = false;
      fields.tid.placeholder = "获取失败，可先填 ID";
      toast(e.message);
    }
    // Both reads use the same CLI lock. A category error needn't block draft suggestions.
    if (cli) await picker.load(account.uid);
    if (!form.isConnected || version !== zoneVersion) return;
    zonesLoaded = loaded;
    updateButtons();
  }
  if (fields.provider) fields.provider.onchange = loadZones;
  if (demo) return loadZones();
  biliupAccount(accountPanel, (current) => {
    account = current;
    if (personalChannel()) loadZones();
  });
  if (!personalChannel()) loadZones();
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
      choose("all");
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
    if (op === "simulate") return await enterSimulation(j);
    if (op === "exit-demo") return stopSimulation();
    if (simulation) return await simulationCommand(op, j);
    if (op === "delete-remote") return deleteDialog(j);
    if (op === "edit" || op === "bilibili") {
      $("#job-page video")?.pause();
      return op === "edit" ? await editor(j) : await publicationEditor(j);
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
    if (op === "review") {
      const result = $("#bili-review");
      const review = await api(url(j) + "/bilibili/review", "POST");
      result.textContent = [review.status, review.reason].filter(Boolean).join(" · ");
      return;
    }
    if (op === "disarm") {
      await api(url(j) + "/bilibili/disarm", "POST");
      return await refresh();
    }
    if (!["cancel", "retry"].includes(op)) return;
    await api(url(j) + "/" + op, "POST");
    modal.close();
    if (op === "retry") choose("all");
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


$("#bili-account-button").onclick = () => {
  if (!simulation) return showBiliupAccount();
  const busy = publishing({bilibili: simulation.record});
  openModal("模拟账号 · Debug", `<div class="bili-account"><strong>${busy ? "投稿中" : "已登录"} · 模拟账号</strong>
    <p class="sub">演练期间不连接 B 站。退出模拟后可管理真实账号。</p></div>`);
};
