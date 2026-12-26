"use strict";

// The browser history owns navigation. Filters and the library layout survive a
// trip back to the creation screen, where the latest tasks are always visible.
const taskList = $("#list");
const currentJobId = () => /^#job\/([a-zA-Z0-9_-]+)$/.exec(location.hash)?.[1];
const library = () => location.hash === "#library";
let layout = "list";
try {
  if (localStorage.getItem("jimaku.layout") === "grid") layout = "grid";
} catch { /* Private browsing can disable local storage. */ }

function taskStatus(j) {
  const b = j.bilibili;
  if (publishing(j)) return `<div class="state"><span class="badge running">${publicationLabel(b)}${b.state === "uploading" ? speedText(b.transfer) : ""}</span>
    ${transferBar(b)}</div>`;
  const state = Object.keys(j.active || {}).length > 1 ? "" : j.status === "running"
    ? `<progress aria-label="任务进度" ${progressValue(j, j.stage, j.percent)} max="100"></progress>`
    : `<span class="meta">${j.status === "done" ? "耗时 " + elapsed(j.ended - j.started) : stages[j.stage] || ""}</span>`;
  const review = b?.state === "submitted" && b.review;
  return `<div class="state">${badge(j)}${state}</div>
    ${j.bilibili ? `<span class="publishing ${review ? reviewTone(review) : b.state === "failed" || b.state === "unknown" ? "danger" : ""}">B 站 · ${review ? html(review.status) : publicationLabel(b)}</span>` : ""}`;
}

function taskCard(j) {
  const done = j.status === "done" && j.files.includes("final.mp4");
  const action = done
    ? `<button class="btn locate" data-op="reveal" data-file="final.mp4" title="在 Finder 中显示成片" aria-label="在 Finder 中显示成片">${icon("folder")}<span>Finder</span></button>`
    : j.status === "done" ? '<button class="cleaned" data-op="view">成片已清理</button>'
    : active(j)
      ? `<button data-op="cancel" ${j.status === "stopping" ? "disabled" : ""}>取消</button>`
      : '<button data-op="retry">重试</button>';
  const poster = j.poster
    ? `<img loading="lazy" decoding="async" draggable="false" src="${url(j)}/poster" alt="">`
    : icon("film");
  const meta = [labels[j.language], labels[j.model], labels[j.position]].join(" · ");
  return `<button class="identity plain" data-op="view" title="${title(j)}">
      <span class="thumb">${poster}
        ${j.duration ? `<sub>${clock(j.duration)}</sub>` : ""}
        ${done ? `<span class="play" data-op="play" title="播放成片">${icon("play")}</span>` : ""}
      </span>
      <span class="names">
        <span class="title">${title(j)}</span>
        <span class="meta">${date(j.queued)}<span class="resolution">${j.resolution ? " · " + html(j.resolution) : ""}</span></span>
      </span>
    </button>
    <div class="params">${labels[j.language]}<span class="meta">${labels[j.model]} · ${labels[j.position]}</span></div>
    <span class="card-info" title="${meta}">${labels[j.language]} · ${labels[j.model]}</span>
    <div class="activity"></div>
    <div class="actions">${action}${!active(j) && !publishing(j) ? `<button class="plain manage-local" data-op="storage" aria-label="管理本地文件" title="管理本地文件">${icon("archive")}</button>` : ""}<button class="plain more" title="查看详情" aria-label="查看详情" data-op="view">${icon("more")}</button></div>`;
}

const filters = {
  current: j => j.status !== "done" || j.files.includes("final.mp4"),
  working: j => active(j) || publishing(j),
  done: j => j.status === "done" && j.files.includes("final.mp4"),
  draft: j => j.bilibili?.state === "draft",
  attention: j => ["failed", "cancelled"].includes(j.status) ||
    ["failed", "unknown"].includes(j.bilibili?.state) || j.bilibili?.season_state === "pending" ||
    (j.bilibili?.state === "submitted" && reviewTone(j.bilibili.review) === "danger"),
  cleaned: j => j.status === "done" && !j.files.includes("final.mp4"),
  all: () => true,
};
function renderTasks() {
  const q = $("#search").value.trim().toLowerCase();
  const matches = library() ? jobs.filter(j =>
    [j.title, j.url, j.bilibili?.draft?.title, j.bilibili?.bvid].join(" ").toLowerCase().includes(q)) : [];
  const shown = library() ? matches.filter(filters[filter]) : jobs.slice(0, 12);
  if (library()) {
    for (const tab of document.querySelectorAll("[data-filter]")) {
      let count = $("small", tab);
      if (!count) {
        count = document.createElement("small");
        tab.append(count);
      }
      const number = String(matches.filter(filters[tab.dataset.filter]).length);
      if (count.textContent !== number) count.textContent = number;
    }
  }
  $("#count").textContent = String(shown.length);
  taskList.setAttribute("aria-busy", "false");

  // Move only changed tasks. Polling must leave other posters, focus and scroll alone.
  if (shown.length) {
    $(".empty", taskList)?.remove();
    const existing = new Map(Array.from(taskList.children, el => [el.dataset.id, el]));
    shown.forEach((job, index) => {
      const card = existing.get(job.id) || document.createElement("article");
      const version = JSON.stringify([job.title, job.url, job.status, job.duration, job.poster,
        job.queued, job.resolution, job.language, job.position, job.model, job.files, publishing(job)]);
      if (card.dataset.id !== job.id) {
        card.dataset.id = job.id;
        card.className = "task";
      }
      if (card.version !== version) {
        card.innerHTML = taskCard(job);
        card.version = version;
        card.activity = null;
      }
      const activity = taskStatus(job);
      if (activity !== card.activity) {
        $(".activity", card).innerHTML = activity;
        card.activity = activity;
      }
      if (taskList.children[index] !== card) taskList.insertBefore(card, taskList.children[index] || null);
      existing.delete(job.id);
    });
    for (const card of existing.values()) card.remove();
  } else {
    const empty = `<div class="empty">${icon(jobs.length ? "search" : "film")}
      <div><h3>${jobs.length ? "没有匹配的任务" : "还没有任务"}</h3>
      <p>${jobs.length ? "试试其他关键词或筛选条件" : "粘贴 YouTube 链接，制作第一条字幕视频"}</p></div>
      ${library() ? '<a class="btn" href="#home">回到工作台</a>' : ""}</div>`;
    if (!$(".empty", taskList) || taskList.dataset.empty !== empty) taskList.innerHTML = empty;
    taskList.dataset.empty = empty;
  }
  updateRail();
}

function updateRail() {
  const tools = $("#rail-buttons");
  const end = taskList.scrollWidth - taskList.clientWidth;
  tools.hidden = library() || end < 2;
  if (tools.hidden) return;
  $('[data-scroll="-1"]').disabled = taskList.scrollLeft <= 1;
  $('[data-scroll="1"]').disabled = taskList.scrollLeft >= end - 1;
}
taskList.addEventListener("scroll", updateRail, {passive:true});
new ResizeObserver(updateRail).observe(taskList);
$("#rail-buttons").onclick = e => {
  const button = e.target.closest("[data-scroll]");
  if (button) taskList.scrollBy({left: Number(button.dataset.scroll) * taskList.clientWidth});
};

function applyLayout() {
  taskList.className = library() ? layout : "rail";
  document.querySelectorAll("[data-layout]").forEach(b =>
    b.setAttribute("aria-pressed", b.dataset.layout === layout));
}
$(".switch").onclick = e => {
  const next = e.target.closest("[data-layout]")?.dataset.layout;
  if (!next || next === layout) return;
  layout = next;
  applyLayout();
  reveal(taskList);
  try { localStorage.setItem("jimaku.layout", layout); } catch { /* session only */ }
};

function navigate() {
  const inLibrary = library(), jid = currentJobId(), seasons = location.hash === "#seasons";
  const page = $("#job-page"), manager = $("#seasons-page");
  if (modal.open) modal.close();
  if (!jid || page.dataset.id !== jid) {
    page.replaceChildren();
    page.version = "";
  }
  page.hidden = !jid;
  manager.hidden = !seasons;
  $(".hero").hidden = $(".collection").hidden = Boolean(seasons || jid);
  document.body.classList.toggle("standalone", Boolean(seasons || jid));
  if (seasons) seasonsPage(manager);
  else manager.replaceChildren();
  if (location.hash === "#biliup") showBiliupAccount();
  document.title = (jid ? "任务详情" : seasons ? "我的合集" : inLibrary ? "任务库" : "字幕工作台") + " · Jimaku";
  document.body.classList.toggle("library", inLibrary);
  $("#shelf-title span").textContent = inLibrary ? "任务库" : "最近任务";
  document.querySelectorAll(".bar nav a").forEach(link => {
    if (link.hash === (seasons ? "#seasons" : inLibrary || jid ? "#library" : "#home")) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  });
  applyLayout();
  if (taskList.getAttribute("aria-busy") === "false") draw();
  reveal(seasons ? manager : jid ? page : $(".collection"));
  taskList.scrollLeft = 0;
  window.scrollTo({top: 0, behavior: "instant"});
}
window.addEventListener("hashchange", navigate);
window.addEventListener("scroll", () => $("#header").classList.toggle("scrolled", scrollY > 16), {passive:true});
function searchTasks() {
  if (!library()) {
    history.pushState(null, "", "#library");
    navigate();
  }
  $("#search").focus();
  $("#search").select();
}
$("#find").onclick = searchTasks;
document.addEventListener("keydown", e => {
  if (e.key === "/" && !e.metaKey && !e.ctrlKey && !e.altKey &&
      !document.querySelector("dialog[open]") && !e.target.matches("input,textarea,select,[contenteditable]")) {
    e.preventDefault();
    searchTasks();
  }
});

const options = $("#options");
const previewFigure = $("figure", options);
const fullscreenButton = $("#fullscreen-preview");

function expandPreview(expanded) {
  options.classList.toggle("previewing", expanded);
  fullscreenButton.title = expanded ? "退出全屏" : "全屏预览";
  fullscreenButton.setAttribute("aria-label", fullscreenButton.title);
  fullscreenButton.innerHTML = icon(expanded ? "shrink" : "expand");
  fullscreenButton.focus({preventScroll: true});
}

function exitPreview() {
  if (document.fullscreenElement === previewFigure) return document.exitFullscreen();
  expandPreview(false);
}

fullscreenButton.onclick = async () => {
  if (options.classList.contains("previewing")) return exitPreview();
  expandPreview(true);
  try {
    await previewFigure.requestFullscreen?.();
  } catch {
    // The dialog already fills the viewport if native fullscreen is blocked.
  }
};
previewFigure.onfullscreenchange = () => {
  if (document.fullscreenElement !== previewFigure) expandPreview(false);
};
// Repeated Escape presses can make a dialog's cancel event non-cancelable.
options.onkeydown = options.oncancel = (event) => {
  if (event.type === "keydown" && event.key !== "Escape") return;
  if (!options.classList.contains("previewing")) return;
  event.preventDefault();
  exitPreview();
};

$("#open-options").onclick = () => options.showModal();
$("#apply-options").onclick = $("#close-options").onclick = () => options.close();
$("#reset-options").onclick = () => {
  $("#preview-ratio").value = $("#source-ratio").hidden ? "16:9" : $("#source-ratio").value;
  for (const name of ["position", "size", "encoding"]) {
    const select = form.elements[name];
    select.selectedIndex = Math.max(0, Array.from(select.options).findIndex(o => o.defaultSelected));
  }
  preview();
};
navigate();
preview();
poll();
setInterval(status, 30000);
