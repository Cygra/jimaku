"use strict";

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
    preview.innerHTML = '<span class="spinner"></span>';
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
      preview.innerHTML = icon("film");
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

async function publicationEditor(j) {
  const endpoint = url(j) + "/bilibili";
  const info = await api(endpoint);
  if (currentJobId() !== j.id) return;
  const {configured} = info;
  let {media, error: mediaError} = info;
  const draft = j.bilibili?.draft || {};
  let auto = ["queued", "running"].includes(j.status);
  const personal = !configured || info.biliup?.saved || !!draft.season;
  let movie = media || info.personal_media;
  const summary = () => movie
    ? `MP4 · ${movie.width} × ${movie.height} · ${clock(movie.duration)} · ${bytes(movie.size)}`
    : auto ? "本次导出完成后可自动投稿。导出失败、取消或重启服务后需重新安排。" : "";
  const original = info.source?.title || j.title || "";
  openModal("B 站投稿", `<form id="bili-form">
    <nav class="compose-nav" aria-label="跳转到投稿区域">
      <button type="button" class="plain" data-pane=".copy-pane">文案</button>
      <button type="button" class="plain" data-pane=".publish-pane">发布设置</button>
    </nav>
    <div class="compose-layout">
      <section class="copy-pane" aria-label="稿件文案">
        <div class="writing-field">
          <div class="writing-row">
            <label for="bili-title">稿件标题 <span class="sub" id="title-count"></span></label>
            <button type="button" class="plain" id="suggest-copy" aria-describedby="writing-cost">${icon("spark")}<span></span></button>
          </div>
          <textarea id="bili-title" name="title" rows="1" placeholder="填写稿件标题，最多 79 字" aria-describedby="title-count">${html(draft.title || original)}</textarea>
          <div id="title-options" class="writing-options" aria-label="原标题和 DeepSeek 建议"></div>
          <div id="suggest-status" role="status"></div>
          <p class="sub" id="writing-cost">生成或翻译时会将原视频文案发给 DeepSeek，消耗 API 余额。</p>
        </div>
        <div class="writing-field">
          <label for="bili-tags">视频标签</label>
          <span class="input"><input id="bili-tags" name="tag" maxlength="199" placeholder="多个标签用逗号分隔" value="${html(draft.tag || "")}"></span>
          <div id="tag-options" class="writing-options"></div>
        </div>
        <div class="writing-field">
          <div class="writing-row">
            <label for="bili-desc">简介正文 <span class="sub" id="desc-count" role="status"></span></label>
            <button type="button" class="plain" id="show-source" aria-expanded="false" aria-controls="source-panel">原视频简介</button>
            <button type="button" class="plain" id="translate-desc" aria-describedby="writing-cost">DeepSeek 翻译</button>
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
          <textarea id="bili-desc" name="desc" aria-describedby="desc-count" rows="9" placeholder="介绍这期视频，或从原视频简介中选用原文、译文">${html(draft.desc || "")}</textarea>
          <div class="writing-row intro">
            <label><input id="include-template" type="checkbox" aria-controls="template-panel"> 添加固定开头</label>
            <button type="button" class="plain" id="show-template" aria-expanded="false" aria-controls="template-panel">编辑开头</button>
            <button type="button" class="plain" id="show-complete" aria-expanded="false" aria-controls="prefix-preview">预览完整简介</button>
          </div>
          <div id="template-panel" class="writing-panel" hidden>
            <textarea name="desc_prefix" aria-label="简介开头" rows="3" maxlength="249" placeholder="例如：本期提供中日双语字幕，欢迎留言指正。"></textarea>
            <div class="writing-row">
              <button type="button" id="load-template">恢复默认开头</button>
              <button type="button" id="save-template">设为新稿件默认开头</button>
              <button type="button" id="clear-template" class="plain">清除默认</button>
            </div>
            <div class="sub" id="default-note"></div>
          </div>
          <div id="prefix-preview" class="writing-text" hidden></div>
        </div>
      </section>
      <section class="publish-pane" aria-label="发布设置">
        <div class="writing-row"><strong>视频封面</strong><button type="button" id="manual-cover" class="plain" hidden>${icon("folder")}在 Finder 中显示封面</button></div>
        <div class="cover-picker">
          <div id="cover-preview"></div>
          <div>
            <div id="cover-status" role="status"></div>
            <div class="cover-actions">
              <input id="cover-file" type="file" accept="image/jpeg,image/png" hidden>
              <button id="cover-choose" type="button">上传图片</button>
              <button id="cover-reset" type="button" class="plain" hidden>恢复 YouTube 封面</button>
            </div>
            <div class="sub">JPEG / PNG · ≥ 960×600 · ≤ 5&nbsp;MB</div>
          </div>
        </div>
        <div class="info"><span id="export-info"></span><span id="upload-method"></span></div>
        <div class="error" id="media-error" hidden></div>
        ${(movie?.soft ?? (j.position === "soft")) ? '<p class="error">软字幕可能在平台转码后丢失，建议先重新导出硬字幕。</p>' : ""}
        <div class="posting-account">
          ${configured ? `<label>投稿账号<select name="provider">
            <option value="biliup" ${personal ? "selected" : ""}>个人账号 · biliup</option>
            <option value="official" ${personal ? "" : "selected"}>开放平台 · 已配置凭证</option>
          </select></label>` : ""}
          <div class="bili-account" ${personal ? "" : "hidden"}></div>
        </div>
        <div class="edit-style">
          <label>创作类型<select name="copyright"><option value="2">转载</option><option value="1">原创</option></select></label>
          <label id="zone">二级分区<span class="input"><input type="number" name="tid" min="1" placeholder="登录后选择，或先填 ID" value="${draft.tid ?? ""}"></span></label>
        </div>
        <a id="source-link" class="sub" href="${html(j.url)}" target="_blank" rel="noreferrer">转载来源 · ${html(j.url)} ↗</a>
        <div id="season-picker" hidden></div>
        <div class="post-flags">
          <label id="only-self"><input type="checkbox" name="only_self" ${draft.only_self ? "checked" : ""}> 仅自己可见</label>
          <label id="no-reprint" hidden><input type="checkbox" name="no_reprint" ${draft.no_reprint ? "checked" : ""}> 禁止他人转载</label>
        </div>
        <details id="manual-post" data-job="${j.id}" ${configured || info.biliup?.saved ? "" : "open"}>
          <summary>手动投稿</summary>
          <p class="sub">复制当前文案，在创作中心选择成片和封面并确认投稿。简介包含已启用的开头。</p>
          <div class="manual-actions">
            <button type="button" data-copy="title">复制标题</button>
            <button type="button" data-copy="tag">复制标签</button>
            <button type="button" data-copy="desc">复制简介</button>
            <button type="button" data-copy="url">复制来源</button>
          </div>
          <div class="manual-actions">
            <span class="sub" id="manual-wait">导出后可取用成片</span>
            <button type="button" id="manual-reveal" hidden>${icon("folder")}在 Finder 中显示成片</button>
            <a id="creator" href="https://member.bilibili.com/platform/upload/video/frame" rel="noopener noreferrer" target="_blank">打开 B 站创作中心 ↗</a>
          </div>
          <textarea id="manual-text" aria-label="手动复制文本" rows="3" readonly hidden></textarea>
        </details>
      </section>
    </div>
    <div class="controls">
      <p class="sub" id="publish-note" role="status"></p>
      <button type="submit">保存本地草稿</button>
      <button type="button" id="precheck" hidden>仅预检</button>
      <button type="button" id="publish" disabled>${auto ? "导出后自动投稿" : "上传并投稿"}</button>
    </div>
  </form>`);
  const form = $("#bili-form"),
    fields = form.elements,
    send = $("#publish"),
    check = $("#precheck"),
    accountPanel = $(".bili-account", form);
  const {prefix: descriptionPrefix, syncTitle} = writingTools(form, endpoint, info, j.bilibili?.draft, j.title);
  manualPosting(form, j, endpoint, descriptionPrefix);
  for (const jump of form.querySelectorAll("[data-pane]")) {
    jump.onclick = () => $(jump.dataset.pane, form).scrollIntoView({block: "start"});
  }
  fields.copyright.value = draft.copyright || 2;
  fields.copyright.onchange = () => {
    $("#source-link").hidden = fields.copyright.value !== "2";
    $('[data-copy="url"]', form).hidden = fields.copyright.value !== "2";
    $("#no-reprint").hidden = fields.copyright.value !== "1";
  };
  fields.copyright.onchange();
  const back = () => modal.close();
  let saving = false, account = null, zonesLoaded = false, zoneVersion = 0,
    cover,
    coverReady;
  const provider = () => fields.provider?.value || "biliup";
  const personalChannel = () => provider() === "biliup";
  const picker = seasonPicker($("#season-picker", form), draft.season, updateButtons, endpoint);
  function showMedia() {
    $("#export-info", form).textContent = summary();
    $("#upload-method", form).textContent = personalChannel() || !media ? "" :
      media.utype === "1" ? "整文件上传" : "分 " + media.parts + " 片上传";
    const error = $("#media-error", form);
    error.hidden = !mediaError || (personalChannel() && !!movie);
    error.textContent = mediaError || "";
  }
  // An export may finish while the author is editing. Keep the draft and the original attempt.
  form.updateJob = async current => {
    syncTitle(current.title);
    if (!auto || saving || ["queued", "running"].includes(current.status)) return;
    auto = false;
    send.textContent = "上传并投稿";
    updateButtons();
    if (current.status === "done" && current.queued === j.queued) {
      $("#export-info", form).textContent = "正在检查新成片…";
      try {
        const latest = await api(endpoint);
        if (!form.isConnected) return;
        media = latest.media;
        movie = media || latest.personal_media;
        mediaError = latest.error;
        j = current;
      } catch (e) {
        mediaError = e.message;
      }
    } else {
      mediaError = "本次导出已停止或变化，请先保存草稿。";
    }
    showMedia();
    updateButtons();
  };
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
    $("#publish-note", form).textContent = ready
      ? !coverReady ? "请确认视频封面，或上传符合要求的图片。"
      : personalChannel() && !picker.ready() ? "请核对合集和小节后再投稿。"
      : (check.hidden ? "" : "仅预检不会上传文件。") + "投稿将发送成片、封面和文案，请确认发布权限。"
      : "草稿仅保存在本机。也可以展开「手动投稿」前往创作中心。";
  }
  const selectedCover = (key, loaded) => {
    cover = key;
    coverReady = loaded;
    const link = $("#manual-cover", form);
    link.hidden = !loaded;
    link.onclick = () => showInFinder(link, endpoint + "/reveal?cover=" + encodeURIComponent(key));
    updateButtons();
  };
  coverPicker(form, endpoint, draft.cover, selectedCover);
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
    const target = personalChannel() ? "UID " + account?.uid : "开放平台账号";
    const destination = data.season ? "\n投稿后尝试加入合集 · " + targetLabel(data.season) : "";
    if (publish && !preview && !confirm(`确认使用 ${target} ${auto ? "在本次导出后自动投稿" : "上传并提交审核"}？\n《${data.title}》${data.only_self ? " · 仅自己可见" : ""}${destination}`)) return;
    saving = true;
    const button = preview ? check : publish ? send : $('button[type="submit"]', form);
    const label = button.textContent;
    button.setAttribute("aria-busy", "true");
    button.textContent = preview ? "预检中…" : publish ? "提交中…" : "保存中…";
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
      button.textContent = label;
      button.removeAttribute("aria-busy");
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
    showMedia();
    zone.innerHTML = '二级分区<span class="input"><input type="number" name="tid" min="1" placeholder="登录后选择，或先填 ID"></span>';
    fields.tid.value = tid;
    updateButtons();
    if (cli && !account) return;
    fields.tid.disabled = true;
    fields.tid.placeholder = "正在获取分区…";
    let loaded = false;
    try {
      const query = cli ? "?provider=biliup&uid=" + account.uid : "";
      const categories = await api("/api/bilibili/categories" + query, "POST");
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
  biliupAccount(accountPanel, (current) => {
    account = current;
    if (personalChannel()) loadZones();
  });
  if (!personalChannel()) loadZones();
}
