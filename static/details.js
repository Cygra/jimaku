"use strict";

function bytes(size) {
  if (!size) return "0 B";
  const n = Math.min(4, Math.floor(Math.log(size) / Math.log(1024)));
  return (size / 1024 ** n).toFixed(n ? 1 : 0) + " " + ["B", "KiB", "MiB", "GiB", "TiB"][n];
}

const creatorUrl = "https://member.bilibili.com/platform/upload-manager/article";
const vidOf = b => b.bvid || "av" + b.aid;
const actionButton = (op, label, style = "", glyph = "") =>
  `<button data-op="${op}" class="${style}">${glyph ? icon(glyph) : ""}${label}</button>`;

function transferBar(b) {
  const value = b.percent != null && b.state === "uploading" ? `value="${b.percent}"` : "";
  return `<progress aria-label="${publicationLabel(b)}" ${value} max="100"></progress>`;
}

function publicationSteps(b) {
  const personal = b.provider === "biliup";
  const steps = [
    ["checking", "核对账号与稿件"],
    ["uploading_cover", "上传封面"],
    ["uploading", "上传成片"],
    ...(personal || b.total > 100 * 1024 ** 2 ? [["merging", personal ? "核对上传清单" : "合并视频分片"]] : []),
    ["submitting", "提交审核"],
  ];
  if (b.draft?.season) steps.push(["adding", "加入合集"]);
  const events = b.events || [];
  const failed = ["failed", "unknown"].includes(b.state);
  const step = failed ? b.failed_at : b.state === "submitted" && b.season_state ? "adding" : b.state;
  const finished = b.state === "deleted" || (b.state === "submitted" && (!b.season_state || b.season_state === "joined"));
  const index = finished ? steps.length : steps.findIndex(([key]) => key === step);
  const started = events.find(e => e.step === "checking");
  const ended = events.find(e => ["failed", "unknown", "submitted"].includes(e.step));
  const duration = started && ended ? elapsed(ended.at - started.at) : "";
  return `<ol class="publish-steps">${steps.map(([key, name], i) => {
    const now = i === index;
    const trouble = now && (failed || b.season_state === "pending");
    const done = i < index;
    const event = events.find(e => e.step === key);
    const next = events.find(e => e.at > event?.at && e.step !== key);
    let label = done ? (event && next ? elapsed(next.at - event.at) : "已完成") :
      trouble ? (b.state === "unknown" ? "待核对" : failed ? "失败" : "待加入") :
      now ? "进行中" : failed ? (b.failed_at ? "未开始" : "未记录") : "等待";
    const video = key === "uploading";
    if (video && now && b.percent != null) label = (trouble ? "失败 · " : "") + b.percent + "%" + (trouble ? "" : speedText(b.transfer));
    let info = "";
    if (video && (now || done) && b.total && (done || b.percent != null)) {
      const sent = done ? b.total : b.sent ?? b.total * (b.percent || 0) / 100;
      info = [now && b.attempt > 1 && "网络中断，已换线重传", now && b.retransmitting && "正在重传分片", b.line?.toUpperCase(),
        (done ? "" : "约 " + bytes(sent) + " / ") + bytes(b.total)].filter(Boolean).join(" · ");
    }
    if (key === "adding") info = targetLabel(b.draft.season);
    return `<li class="${done ? "complete" : trouble ? "problem" : now ? "current" : ""}">
      <span class="step-index">${done ? icon("check") : trouble ? "!" : i + 1}</span>
      <div><div class="step-title">${name}<span>${label}</span></div>
        ${now && !trouble ? transferBar(b) : ""}
        ${info ? `<div class="sub">${html(info)}</div>` : ""}
        ${video && now && !trouble && personal ? '<div class="sub">按发送量估算，重传可能重复计数。平台确认后显示 100%。</div>' : ""}
      </div></li>`;
  }).join("")}</ol>${duration ? `<div class="sub">本次投稿用时 ${duration}</div>` : ""}`;
}

const checkingReview = new Set();
function reviewTone(review) {
  if (!review) return "";
  if (review.reason || /未通过|不通过|退回|驳回|锁定|退稿|失败|打回/.test(review.status)) return "danger";
  return /通过|已发布|开放浏览|已开放|正常/.test(review.status) ? "approved" : "pending";
}

async function queryReview(j) {
  if (checkingReview.has(j.id)) return;
  checkingReview.add(j.id);
  drawDetail();
  try {
    const review = await api(url(j) + "/bilibili/review", "POST");
    // Ignore any older poll that was in flight before the review was saved.
    ++refreshId;
    const current = jobs.find(item => item.id === j.id);
    if (current?.bilibili?.state === "submitted") current.bilibili.review = review;
    if (currentJobId() === j.id) toast("审核状态已更新 · " + review.status);
  } catch (e) {
    if (currentJobId() === j.id) toast("查询失败 · " + e.message);
  } finally {
    checkingReview.delete(j.id);
    draw();
  }
}

function reviewPanel(j) {
  const b = j.bilibili, result = b.review;
  const checking = checkingReview.has(j.id);
  return `<div id="bili-review" class="${reviewTone(result)}">
    <div role="status">
      <strong>${checking ? "正在查询审核状态…" : result ? html(result.status) : "尚未查询审核状态"}</strong>
      ${result ? `<div class="sub">上次查询 · ${date(result.at)}</div>` : ""}
    </div>
    <button data-op="review" aria-busy="${checking}" ${checking || publishing(j) ? "disabled" : ""}>
      ${icon("refresh")}${checking ? "查询中…" : result ? "重新查询" : "查询审核状态"}
    </button>
    ${result?.reason ? `<div class="review-reason">${html(result.reason)}</div>` : ""}
  </div>`;
}

function publicationPanel(j) {
  const b = j.bilibili;
  const submitting = publishing(j);
  const canEdit = !submitting && !["armed", "submitted", "unknown"].includes(b?.state) && j.status !== "stopping";
  const buttons = [];
  let note = "", id = "";
  if (b?.state === "submitted") {
    if (b.provider === "biliup") {
      id = `<a href="https://www.bilibili.com/video/${vidOf(b)}" target="_blank" rel="noreferrer">${vidOf(b)} ↗</a>`;
      if (!submitting) buttons.push(actionButton("delete-remote", "删除 B 站稿件", "danger plain"));
    } else id = html(b.resource_id);
    note = b.season_state === "pending" ? "审核通过后可重试加入合集，无需重新投稿。" : "本地重新导出不会更新已提交的稿件。";
    if (b.season_state === "pending" && !submitting) buttons.unshift(actionButton("join-season", "重试加入合集"));
  } else if (b?.state === "armed") {
    buttons.push(actionButton("disarm", "取消自动投稿"));
  } else if (canEdit) {
    const cleaned = j.status === "done" && !j.files.includes("final.mp4");
    const label = cleaned ? "编辑草稿" : b?.state === "failed" ? "检查并重试" : b?.state === "draft" ? "继续编辑" : "B 站投稿";
    buttons.push(actionButton("bilibili", label, "primary", "send"));
    if (cleaned) note = "本地成片已清理，重新导出后可以上传。";
    else if (b?.state === "deleted") note = "B 站稿件已删除，本地文案和文件仍保留。";
    else if (!b?.error) note = "准备封面和文案，保存本地草稿或上传至 B 站。";
  }
  const account = b?.provider === "official" ? "开放平台" : b?.uid ? "UID " + b.uid : "";
  const info = [account, b?.draft?.only_self && "仅自己可见", id].filter(Boolean).join(" · ");
  return `<div class="panel-heading"><h2>${icon("tv")}B 站投稿</h2>
    <span class="publish-state ${b?.error ? "danger" : ""}">${b ? publicationLabel(b) : "尚未投稿"}</span></div>
    ${info ? `<div class="sub">${info}</div>` : ""}
    ${b?.draft?.title ? `<p class="draft-title">${html(b.draft.title)}</p>` : ""}
    ${b?.state === "submitted" ? reviewPanel(j) : ""}
    ${b && !["draft", "armed"].includes(b.state) ? publicationSteps(b) : ""}
    ${b?.error ? `<div class="error">${html(b.error)}${["submitted", "unknown"].includes(b.state) ?
      ` <a href="${creatorUrl}" target="_blank" rel="noreferrer">去创作中心核对 ↗</a>` : ""}</div>` : ""}
    ${note ? `<p class="sub publish-hint">${html(note)}</p>` : ""}
    ${buttons.length ? `<div class="post-actions">${buttons.join("")}</div>` : ""}`;
}

function drawDetail() {
  const page = $("#job-page");
  const j = jobs.find(item => item.id === currentJobId());
  if (!j) {
    page.innerHTML = '<div class="empty">找不到此任务。<a href="#library">返回任务库</a></div>';
    page.version = "";
    return;
  }
  page.dataset.id = j.id;
  const version = JSON.stringify([j.id, j.status, j.files, j.ended, j.editable, j.model, j.tos_pending, j.reusable, j.title, j.poster, j.duration, j.resolution]);
  const done = j.status === "done";
  const video = j.files.includes("final.mp4");
  const busy = publishing(j);
  if (page.version !== version) {
    page.version = version;
    const canSwitch = ["failed", "cancelled"].includes(j.status) && !j.editable && !j.has_transcript && !j.tos_pending;
    const media = done && video ? player(j) : `<div class="still">
        ${j.poster ? `<img src="${url(j)}/poster" alt="">` : icon("film")}
        <span>${done ? "本地成片已清理" : active(j) ? "等待导出成片" : labels[j.status]}</span></div>`;
    page.innerHTML = `<a class="crumb" href="#library">${icon("left")}任务库</a>
      <h1>${title(j)}</h1>
      <div class="info"><span>${date(j.queued)}</span><span>${labels[j.model]} · ${labels[j.language]} · ${labels[j.position]}</span>
        <span>${html(j.resolution)}${j.duration ? " · " + clock(j.duration) : ""}</span>
        <a href="${html(j.url)}" target="_blank" rel="noreferrer">原视频 ↗</a></div>
      <div class="job-layout ${active(j) ? "working" : ""}">
        <div class="job-media">${media}
          ${!done && video ? '<p class="hint">当前 MP4 是上一次成功导出的版本。</p>' : ""}
          <div class="files">${j.files.map(f => `<button class="${f === "final.mp4" ? "primary" : ""}" data-op="reveal" data-file="${f}" title="在 Finder 中显示 ${files[f]}" aria-label="在 Finder 中显示 ${files[f]}">${icon("folder")}${files[f]}${f === "final.mp4" && j.export_size ? " · " + bytes(j.export_size) : ""}</button>`).join("")}</div>
        </div>
        <aside id="bili-panel" class="surface"></aside>
        <div class="processing surface">
          <div class="panel-heading"><h2>字幕处理</h2><div class="job-status"></div></div>
          <div class="process-info"></div>
          <details class="process" ${done ? "" : "open"}>
            <summary>查看处理步骤${done ? " · 耗时 " + elapsed(j.ended - j.started) : ""}</summary>
            <ul class="timeline"></ul>
          </details>
          ${canSwitch ? `<div class="model-switch"><label>下次转写<select id="next-model">${$("#model").innerHTML}</select></label>
            <button data-op="model" disabled>保存选择</button></div><p id="next-info" class="sub"></p>` : ""}
          ${j.editable && !j.reusable ? '<p class="sub">原片已清理，重新导出时会重新下载原片。</p>' : ""}
          <div class="process-actions">
            ${active(j) ? actionButton("cancel", "取消任务") :
            (j.editable ? actionButton("edit", "校对与重新导出", "", "edit") : "") +
            (!done ? actionButton("retry", "重试", "primary", "refresh") : "") +
            actionButton("storage", "管理本地文件", "plain subtle", "archive")}
          </div>
        </div>
      </div>`;
    if (canSwitch) {
      const select = $("#next-model", page);
      select.value = j.model;
      select.onchange = () => {
        const saved = select.value === j.model;
        $('[data-op="model"]', page).disabled = saved;
        $('[data-op="retry"]', page).disabled = !saved;
        $("#next-info", page).textContent = modelInfo(select.value, j.duration) + (saved ? "" : "保存后点「重试」才会开始。");
      };
      select.onchange();
    }
  }
  $(".process-actions", page).hidden = busy;
  const cancel = $('[data-op="cancel"]', page);
  if (cancel) cancel.disabled = j.status === "stopping";
  const update = (selector, markup) => {
    const host = $(selector, page);
    if (host.content !== markup) {
      host.innerHTML = markup;
      host.content = markup;
    }
  };
  update(".job-status", badge(j));
  update(".process-info", (j.error ? `<div class="error">${html(j.error)}</div>` : "") +
    (j.note ? `<p class="sub">${html(j.note)}</p>` : ""));
  update(".timeline", Object.entries(stages)
    .filter(([k]) => !(k === "translate" && j.language === "ja"))
    .map(([k,v]) => `<li class="${j.active?.[k] !== undefined ? "in-progress" : ""}"><span>${v}${k === "encode" && j.encoder ? " · " + html(j.encoder) : ""}</span><span>${stageStatus(j, k)}</span>
      ${j.active?.[k] !== undefined ? `<progress max="100" aria-label="${v}" ${progressValue(j, k, j.active[k])}></progress>` : ""}</li>`).join(""));
  update("#bili-panel", publicationPanel(j));
}

function deleteDialog(j) {
  const b = j.bilibili, vid = vidOf(b);
  openModal("删除 B 站稿件", `<form id="delete-remote">
    <h3>${html(b.draft.title || j.title)}</h3>
    <p class="sub">UID ${b.uid} · ${vid}</p>
    <p class="error">将从 B 站永久删除这条稿件。本机任务、视频与字幕不会被删除。</p>
    <label>输入 ${vid} 确认<span class="input"><input autocomplete="off" required></span></label>
    <div class="controls"><button type="button">取消</button><button class="destructive" disabled>永久删除稿件</button></div>
  </form>`);
  const form = $("#delete-remote"), input = $("input", form), confirm = $(".destructive", form);
  input.oninput = () => confirm.disabled = input.value.trim() !== vid;
  $('button[type="button"]', form).onclick = () => modal.close();
  form.onsubmit = async e => {
    e.preventDefault();
    if (confirm.disabled || input.value.trim() !== vid) return;
    input.disabled = confirm.disabled = true;
    confirm.textContent = "正在核对并删除…";
    let message;
    try {
      await api(url(j) + "/bilibili/delete?uid=" + b.uid, "POST", {confirm: vid});
      message = "B 站稿件已删除";
    } catch (error) {
      message = error.message;
    } finally {
      if (form.isConnected) modal.close();
      toast(message);
      await refresh().catch(error => toast(error.message));
    }
  };
}

async function storageDialog(j) {
  const endpoint = url(j) + "/storage";
  const {groups, queued} = await api(endpoint);
  const names = {
    source: ["本地原片", "再次导出时需重新下载，其他任务已复用的原片不受影响。"],
    export: ["成片 MP4", "清理后无法播放或上传，需重新导出。"],
    cache: ["临时音视频", "包含下载分片、提取的音频和导出中断时的临时文件。"]
  };
  openModal("管理本地文件", `<form id="clean-local">
    <h3>${title(j)}</h3><p class="sub">选择要清理的文件。保留任务、字幕、简介、封面与投稿信息。</p>
    ${Object.entries(names).map(([key, [name, desc]]) => {
      const {size, shared} = groups[key];
      return `<label class="file-group"><input type="checkbox" name="group" value="${key}" ${size ? "" : "disabled"}>
        <span>${name}<small>${desc}${shared ? " 有 " + bytes(shared) + " 仍由其他任务共用，不计入可释放空间。" : ""}</small></span>
        <span>${size ? bytes(size) : "无文件"}</span></label>`;
    }).join("")}
    <div class="writing-row"><span class="sub" role="status"></span><button class="primary" disabled>清理所选文件</button></div>
    <details><summary class="danger">彻底删除本地任务</summary>
      <p class="sub">连同原片、成片、字幕、封面、文案和本地投稿记录一起删除。B 站稿件不受影响。此操作不可撤销。</p>
      <button type="button" class="destructive">删除整个任务</button>
    </details></form>`);
  const form = $("#clean-local", body), submit = $(".primary", form), all = $(".destructive", form);
  const selected = () => Array.from(form.querySelectorAll(":checked"), el => el.value);
  form.onchange = () => {
    const amount = selected().reduce((n, key) => n + groups[key].size - groups[key].shared, 0);
    $('[role="status"]', form).textContent = "预计释放 " + bytes(amount);
    submit.disabled = !selected().length;
  };
  form.onchange();
  async function remove(entire) {
    const groups = selected();
    if (!entire && !groups.length) return;
    const summary = entire ? "彻底删除任务及所有本地文件" : "永久清理" + groups.map(k => names[k][0]).join("、");
    if (!confirm(`${summary}？\n《${j.title || j.url}》\n不可撤销，B 站稿件不受影响。`)) return;
    all.disabled = submit.disabled = true;
    try {
      if (entire) await api(url(j) + "?queued=" + queued, "DELETE");
      else await api(endpoint, "POST", {groups, queued});
      if (form.isConnected) modal.close();
      if (entire && currentJobId() === j.id) location.hash = "#library";
      await Promise.all([refresh(), status()]);
      toast(entire ? "本地任务已删除" : "已清理所选文件");
    } catch (error) {
      toast(error.message);
      all.disabled = false;
      form.onchange();
    }
  }
  form.onsubmit = e => { e.preventDefault(); remove(false); };
  all.onclick = () => remove(true);
}
