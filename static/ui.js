"use strict";
const $ = (s, root = document) => root.querySelector(s);
const icons = {
  link: "M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2 M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0M15 15l6 6",
  plus: "M12 4v16M4 12h16",
  close: "M6 6l12 12M18 6 6 18",
  gear: "M10 2h4l.7 2.5 2.3 1.3 2.5-.5 2 3.4-1.7 2v2.6l1.7 2-2 3.4-2.5-.5-2.3 1.3L14 22h-4l-.7-2.5L7 18.2l-2.5.5-2-3.4 1.7-2v-2.6l-1.7-2 2-3.4 2.5.5 2.3-1.3zM15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0",
  shield: "M12 2l8 3v6q0 7-8 11-8-4-8-11V5zM8.5 11.7l2.5 2.5 4.8-5",
  play: "M8 5v14l11-7z",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  more: "M5 12h.3m6.5 0h.3m6.5 0h.3",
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
  small: "Small",
  base: "Base",
  turbo: "Turbo",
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
const time = (t) => (t < 60 ? (t < 0.1 ? "<0.1" : t.toFixed(1)) + " 秒" : clock(t));
const url = (j) => "/api/jobs/" + j.id,
  file = (j, f) => url(j) + "/files/" + f;
const active = (j) => ["queued", "running", "stopping"].includes(j.status);
const title = (j) => html(j.title || j.url);
let jobs = [],
  filter = "all",
  detail = null,
  timer,
  health,
  lastView = "",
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
  try {
    r = await fetch(path, {
      method,
      headers: { "X-Jimaku": "1", "Content-Type": "application/json" },
      body: data ? JSON.stringify(data) : undefined,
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
  const matches = jobs.filter((j) => j.reusable && id && j.url.endsWith("v=" + id));
  const source = matches.find((j) => j.model === $("#model").value) || matches[0];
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
      (source.model === $("#model").value ? "及可用的原始字幕缓存" : "，用新模型转写") +
      "。取消勾选可重新下载。";
  }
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
  $("#size").disabled = pos === "soft";
  $("#profile-info").textContent = profileHelp(pos, $("#encoding").value);
  $("#preview").className = [pos, $("#size").value, lang].join(" ");
  $("#example").textContent = {
    band: "独立底栏保留原画面，不遮挡视频内容",
    bottom: "字幕叠加在画面底部，保留原始比例",
    top: "字幕叠加在画面顶部，避开底部文字",
    soft: "播放器决定样式，可关闭。H.264 无需重编码",
  }[pos];
  $("#privacy").textContent =
    lang === "ja"
      ? "仅在本机转写，不调用翻译服务。"
      : health && !health.key
        ? "未配置密钥。日语转写将保留，可在配置后重试。"
        : "仅将日语字幕文本发送至 DeepSeek 翻译，音视频留在本机。";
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
}
$("#tabs").onclick = (e) => {
  if (e.target.dataset.filter) choose(e.target.dataset.filter);
};
$("#search").oninput = () => draw();
function stageStatus(j, k) {
  if (j.reused?.includes(k)) return "已复用";
  if (j.active?.[k] !== undefined) return "进行中 · " + j.active[k] + "%";
  const interval = j.intervals?.[k];
  if (k in j.times) {
    if (interval) return interval[0].toFixed(1) + "–" + interval[1].toFixed(1) + " 秒 · " + time(j.times[k]);
    return (j.intervals ? "已复用 · " : "") + time(j.times[k]);
  }
  return k === j.stage ? j.percent + "%" : "—";
}
function badge(j) {
  if (j.status === "running" && Object.keys(j.active || {}).length > 1) {
    return Object.entries(j.active)
      .map(([k, v]) => `<span class="badge running">${stages[k]} ${v}%</span>`)
      .join(" ");
  }
  const label =
    j.status === "running" && j.stage ? stages[j.stage] + " " + j.percent + "%" : labels[j.status];
  return `<span class="badge ${j.status}">${label}</span>`;
}
function row(j) {
  const action =
    j.status === "done"
      ? `<a class="btn" href="${file(j, "final.mp4")}">${icon("download")}下载</a>`
      : active(j)
        ? `<button data-op="cancel" ${j.status === "stopping" ? "disabled" : ""}>取消</button>`
        : '<button data-op="retry">重试</button>';
  let state =
    j.status === "running"
      ? Object.keys(j.active || {}).length > 1
        ? ""
        : `<progress value="${j.percent}" max="100"></progress>`
      : `<span class="meta">${j.status === "done" ? (j.queued - j.created > 1 ? "本次 " : "用时 ") + time(j.ended - j.started) : stages[j.stage] || "等待处理"}</span>`;
  return `<article class="task" data-id="${j.id}">
    <button class="identity plain" data-op="view">
      <span class="thumb">${j.poster ? `<img src="${url(j)}/poster" alt="">` : icon("film")}${j.duration ? `<sub>${clock(j.duration)}</sub>` : ""}</span>
      <span class="names"><span class="title">${title(j)}</span><span class="meta">${date(j.queued)} ${j.resolution ? " · " + html(j.resolution) : ""}</span></span>
    </button>
    <div class="params">${labels[j.language]}<span class="meta">${labels[j.model]} · ${labels[j.position]}</span></div>
    <div class="state">${badge(j)}${state}</div>
    <div class="actions">${action}<button class="plain more" title="查看详情" aria-label="查看详情" data-op="view">${icon("more")}</button></div>
    </article>`;
}
function draw() {
  matchSource();
  const q = $("#search").value.trim().toLowerCase();
  const shown = jobs.filter(
    (j) =>
      (j.title + " " + j.url).toLowerCase().includes(q) &&
      (filter === "all" ||
        filter === j.status ||
        (filter === "working" && active(j)) ||
        (filter === "attention" && ["failed", "cancelled"].includes(j.status))),
  );
  $("#count").textContent = jobs.length;
  const view = shown.length
    ? shown.map(row).join("")
    : `<div class="empty">${icon("film")}<h3>${!q && !jobs.length ? "还没有任务" : "没有匹配的任务"}</h3>${!q && !jobs.length ? "粘贴 YouTube 链接，生成第一条字幕视频" : "试试其他关键词或筛选条件"}</div>`;
  if (view !== lastView) {
    $("#list").innerHTML = view;
    lastView = view;
  }
  if (detail) {
    const job = jobs.find((j) => j.id === detail);
    if (!job) modal.close();
    else if (body.dataset.version !== JSON.stringify(job)) show(job);
  }
}
function openModal(heading, content) {
  $("#heading").textContent = heading;
  body.innerHTML = content;
  if (!modal.open) modal.showModal();
  modal.scrollTop = 0;
}
$("#close").onclick = () => modal.close();
modal.onclose = () => {
  detail = null;
  body.replaceChildren();
  body.dataset.version = "";
};
function player(j) {
  const track =
    j.position === "soft"
      ? `<track default kind="subtitles" label="${labels[j.language]}" srclang="${j.language === "ja" ? "ja" : "zh"}" src="${url(j)}/subtitles.vtt?v=${j.ended}">`
      : "";
  const poster = j.poster ? `poster="${url(j)}/poster"` : "";
  return `<video controls preload="metadata" ${poster} src="${file(j, "final.mp4")}?inline=true&v=${j.ended}">${track}</video>`;
}
function show(j) {
  detail = j.id;
  body.dataset.version = JSON.stringify(j);
  const old = j.status !== "done" && j.files.includes("final.mp4");
  const actions = active(j)
    ? '<button data-op="cancel">取消任务</button>'
    : `<button class="danger" data-op="delete">删除任务</button>${j.editable ? '<button data-op="edit">校对与重新导出</button>' : ""}${j.status !== "done" ? '<button class="primary" data-op="retry">重试</button>' : ""}`;
  openModal(
    "任务详情",
    `<div data-id="${j.id}">
    <h3>${title(j)}</h3><div class="info">${badge(j)}<span>${labels[j.model]} · ${labels[j.language]} · ${labels[j.position]}</span><a href="${html(j.url)}" target="_blank" rel="noreferrer">原视频 ↗</a></div>
    ${j.error ? `<div class="error">${html(j.error)}</div>` : ""}
    ${old ? '<p class="hint">当前 MP4 是上一次成功导出的版本。</p>' : ""}
    ${j.status === "done" ? player(j) : ""}
    <ul class="timeline">${Object.entries(stages)
      .filter(([k]) => !(k === "translate" && j.language === "ja"))
      .map(
        ([k, v]) =>
          `<li><span>${v}${k === "encode" && j.encoder ? " · " + html(j.encoder) : ""}</span><span>${stageStatus(j, k)}</span></li>`,
      )
      .join("")}</ul>
    <div class="sub">${html(j.note)} ${j.intervals ? "时间区间从本次启动算起，重叠步骤同时运行。" : "各步骤用时包含已复用的结果。"}${j.status === "done" ? "本次用时 " + time(j.ended - j.started) : ""}</div>
    <div class="files">${j.files.map((f) => `<a class="btn ${f === "final.mp4" ? "primary" : ""}" href="${file(j, f)}">${icon("download")}${files[f]}</a>`).join("")}</div>
    <div class="controls">${actions}</div></div>`,
  );
}
async function editor(j) {
  const items = await api(url(j) + "/lines");
  detail = null;
  openModal(
    "校对与重新导出",
    `<div class="edit-style">
    <label>字幕位置<select id="edit-position">${$("#position").innerHTML}</select></label>
    <label>字号<select id="edit-size">${$("#size").innerHTML}</select></label>
    <label>视频编码<select id="edit-encoding">${$("#encoding").innerHTML}</select></label></div>
    <p class="profile" id="edit-info"></p>
    <p class="sub">不会再调用 DeepSeek。请同步修改译文，清空同一句的所有文本可移除该句。导出成功后替换原成片。</p>
    ${j.files.includes("final.mp4") ? player(j) : ""}
    <div class="lines">${items
      .map(
        (
          c,
          i,
        ) => `<div class="line"><button class="plain" data-seek="${c.start}">${clock(c.start / 1000)}</button>
      <textarea maxlength="1000" aria-label="日语 ${i + 1}" lang="ja" data-lang="ja">${html(c.ja)}</textarea>
      ${j.language !== "ja" ? `<textarea maxlength="1000" aria-label="中文 ${i + 1}" data-lang="zh">${html(c.zh)}</textarea>` : ""}</div>`,
      )
      .join("")}</div>
    <div class="controls"><button id="back">返回</button><button class="primary" id="rebuild">保存并重新导出</button></div>`,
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
  $("#back").onclick = () => show(j);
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
    if (op === "view") return show(j);
    if (op === "edit") return await editor(j);
    if (op === "delete" && !confirm("删除此任务和本机任务目录内的全部视频、字幕及缓存？此操作不可撤销。"))
      return;
    if (op === "delete") await api(url(j), "DELETE");
    else await api(url(j) + "/" + op, "POST");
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
    $("span", btn).textContent = ok ? "本地服务在线" : "缺少依赖";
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
  detail = null;
  if (!health) return toast("请在项目目录执行 ./start.sh 启动服务");
  openModal(
    "本机环境",
    `<ul class="timeline">
    <li>本地依赖<span>${health.missing.length ? html(health.missing.join(", ")) + " 未安装" : "已就绪"}</span></li>
    <li>Whisper 引擎<span>${health.native ? "本机优化版" : "系统版"} whisper.cpp</span></li>
    <li>DeepSeek 密钥<span>${health.key ? "已配置" : "未配置"}</span></li>
    <li>本机可用空间<span>${health.free} GB</span></li>
    <li>任务目录<span>项目下的 data/</span></li></ul>
    <p class="sub">密钥保存在本机 .env 文件中，修改后在下次翻译时生效。使用「日语原文」可跳过翻译。每次只运行一个任务，关闭此页面不影响后台处理。</p>`,
  );
};
async function refresh() {
  const seq = ++refreshId;
  const result = await api("/api/jobs");
  if (seq === refreshId) {
    jobs = result;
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
  setTimeout(poll, jobs.some(active) ? 1000 : 4000);
}
preview();
poll();
setInterval(status, 30000);
