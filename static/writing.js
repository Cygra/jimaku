"use strict";

// Keep generated options separate from the editable draft until the user chooses one.
function writingTools(form, endpoint, info, draft, jobTitle) {
  const find = (selector) => form.querySelector(selector);
  const fields = form.elements;
  const suggest = find("#suggest-copy"),
    translate = find("#translate-desc"),
    showSource = find("#show-source"),
    refresh = find("#refetch-source"),
    sourcePanel = find("#source-panel");
  let source = info.source,
    options = info.writing,
    busy = false;

  function toggle(button, panel, open) {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", String(open));
  }
  function choice(text, action) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = text;
    button.onclick = action;
    return button;
  }
  const tags = () =>
    fields.tag.value
      .split(/[,，]/)
      .map((t) => t.trim())
      .filter(Boolean);
  function markSelection() {
    const active = new Set(tags());
    for (const button of find("#tag-options").children)
      button.setAttribute("aria-pressed", String(active.has(button.textContent)));
    const title = fields.title.value.trim();
    const length = [...title].length;
    const counter = find("#title-count");
    counter.textContent = length + " / 79";
    counter.classList.toggle("danger", length > 79);
    fields.title.setCustomValidity(length > 79 ? "请将稿件标题缩短至 79 字以内。" : "");
    for (const button of find("#title-options").children) {
      button.setAttribute("aria-pressed", String(button.dataset.title === title));
    }
  }
  function toggleTag(tag) {
    const items = new Set(tags());
    if (!items.delete(tag)) items.add(tag);
    const value = [...items].join(",");
    if ([...value].length > 199) return toast("标签合计不能超过 199 字。");
    fields.tag.value = value;
    markSelection();
  }
  function renderTitles() {
    const original = source?.title || jobTitle;
    const candidates = [];
    if (original) candidates.push(["原标题", original]);
    for (const title of options.titles || []) candidates.push(["DeepSeek", title]);
    const rows = candidates.map(([name, title]) => {
      const button = choice("", () => {
        fields.title.value = title;
        markSelection();
      });
      button.dataset.title = title;
      button.innerHTML = `<span>${name}</span><span>${html(title)}</span>${icon("check")}`;
      return button;
    });
    find("#title-options").replaceChildren(...rows);
    markSelection();
  }
  function syncTitle(title) {
    if (!title || title === jobTitle || source?.title) return;
    if (!fields.title.value && !jobTitle) fields.title.value = title;
    jobTitle = title;
    renderTitles();
  };
  function renderOptions() {
    find("#suggest-copy span").textContent = options.titles?.length ? "DeepSeek 换一批" : "DeepSeek 生成标题和标签";
    renderTitles();
    find("#tag-options").replaceChildren(
      ...(options.tags || []).map((tag) => choice(tag, () => toggleTag(tag))),
    );
    markSelection();
    find("#original-desc").textContent = source?.description || (source ? "原视频没有简介。" : "");
    find("#use-source").disabled = !source?.description;
    find("#translated-block").hidden = !options.translation;
    find("#translated-desc").textContent = options.translation || "";
    showSource.textContent = options.translation ? "原文和译文" : "原视频简介";
    translate.textContent = options.translation ? "重新翻译" : "DeepSeek 翻译";
  }
  async function request(action) {
    if (busy) return;
    busy = true;
    const generating = action === "suggest";
    const status = find(generating ? "#suggest-status" : "#source-status");
    if (!generating) toggle(showSource, sourcePanel, true);
    status.classList.remove("danger");
    status.textContent = generating
      ? "正在生成标题和标签…"
      : action === "translate"
        ? "正在获取并翻译原简介…"
        : "正在获取 YouTube 简介…";
    const trigger = generating ? suggest : action === "translate" ? translate : refresh;
    trigger.setAttribute("aria-busy", "true");
    for (const button of [suggest, translate, refresh, showSource]) button.disabled = true;
    try {
      const response = await api(
        endpoint + (action === "source" ? "/source?refresh=true" : "/deepseek/" + action),
        "POST",
      );
      if (!form.isConnected) return;
      const next = action === "source" ? response : response.source;
      if (JSON.stringify(next) !== JSON.stringify(source)) {
        options = {};
        form.dispatchEvent(new Event("sourcechange"));
      }
      source = next;
      if (generating) Object.assign(options, { titles: response.titles, tags: response.tags });
      if (action === "translate") options.translation = response.translation;
      renderOptions();
      status.textContent = generating && !source?.description ? "本次仅根据原视频标题生成。" : "";
      if (!generating) sourcePanel.scrollIntoView({ block: "nearest" });
    } catch (e) {
      status.classList.add("danger");
      status.textContent = e.message;
    } finally {
      trigger.removeAttribute("aria-busy");
      busy = false;
      for (const button of [suggest, translate, refresh, showSource]) button.disabled = false;
    }
  }
  fields.tag.oninput = markSelection;
  fields.title.oninput = () => {
    if (fields.title.value.includes("\n")) fields.title.value = fields.title.value.replace(/\n+/g, " ");
    markSelection();
  };
  suggest.onclick = () => request("suggest");
  translate.onclick = () => request("translate");
  refresh.onclick = () => request("source");
  showSource.onclick = () => {
    if (!source && sourcePanel.hidden) return request("source");
    toggle(showSource, sourcePanel, sourcePanel.hidden);
    if (!sourcePanel.hidden) sourcePanel.scrollIntoView({ block: "nearest" });
  };
  renderOptions();

  const template = fields.desc_prefix,
    enabled = find("#include-template"),
    preview = find("#prefix-preview"),
    editor = find("#template-panel"),
    showTemplate = find("#show-template");
  let defaultText = info.template;
  const restore = find("#load-template"), save = find("#save-template"), clear = find("#clear-template");
  function defaultNote() {
    restore.disabled = !defaultText;
    clear.hidden = !defaultText;
    save.disabled = !template.value.trim() || template.value.trim() === defaultText;
    find("#default-note").textContent = (defaultText ? "新稿件会自动加上默认开头。清除默认不会改动本次内容或已有草稿。" :
      "编辑只影响本次投稿。设为默认后，新稿件会自动加上这段话。");
  }
  template.value = draft?.desc_prefix || defaultText;
  enabled.checked = Boolean(draft ? draft.desc_prefix : defaultText);
  const prefix = () => (enabled.checked ? template.value.trim() : "");
  function updateDescription() {
    const before = prefix();
    const text = [before, fields.desc.value.trim()].filter(Boolean).join("\n\n");
    const count = [...text].length;
    const label = find("#desc-count");
    label.classList.toggle("danger", count > 249);
    label.textContent =
      count +
      " / 249 字" +
      (count > 249 ? "，请精简 " + (count - 249) + " 字后再保存或投稿。" : "");
    fields.desc.setCustomValidity(count > 249 ? label.textContent : "");
    preview.textContent = text || "未填写简介";
    preview.classList.toggle("blank", !text);
    showTemplate.textContent = editor.hidden ? "编辑开头" : "收起";
    defaultNote();
  }
  function useDescription(text) {
    fields.desc.value = text;
    updateDescription();
    toggle(showSource, sourcePanel, false);
    fields.desc.focus();
  }
  find("#use-source").onclick = () => useDescription(source.description);
  find("#use-translation").onclick = () => useDescription(options.translation);
  fields.desc.oninput = updateDescription;
  function expand(open) {
    toggle(showTemplate, editor, open);
    if (open) template.focus({preventScroll: true});
    updateDescription();
  }
  enabled.onchange = () => expand(enabled.checked);
  template.oninput = () => {
    enabled.checked = !!template.value.trim();
    updateDescription();
  };
  showTemplate.onclick = () => expand(editor.hidden);
  const complete = find("#show-complete");
  complete.onclick = () => {
    toggle(complete, preview, preview.hidden);
    if (!preview.hidden) preview.scrollIntoView({block: "nearest"});
  };
  restore.onclick = () => {
    template.value = defaultText;
    template.oninput();
  };
  async function setDefault(text) {
    save.disabled = clear.disabled = true;
    try {
      await api("/api/bilibili/template", "POST", {text});
      defaultText = text;
      if (form.isConnected) toast(text ? "已设为新稿件的默认开头" : "已清除默认开头，本次简介保持不变");
    } catch (err) {
      if (form.isConnected) toast(err.message);
    } finally {
      clear.disabled = false;
      defaultNote();
    }
  }
  save.onclick = () => setDefault(template.value.trim());
  clear.onclick = () => setDefault("");
  updateDescription();
  return {prefix, syncTitle};
}

// The same draft can be taken to the user's browser without a developer account.
function updateExportLinks(panel, job) {
  const ready = job.status === "done" && job.files.includes("final.mp4");
  $("#manual-wait", panel).hidden = ready;
  const reveal = $("#manual-reveal", panel);
  if (reveal) reveal.hidden = !ready;
}

function manualPosting(form, job, endpoint, prefix) {
  const panel = $("#manual-post", form),
    fields = form.elements,
    fallback = $("#manual-text", panel);
  updateExportLinks(panel, job);
  const reveal = $("#manual-reveal", panel);
  reveal.onclick = () => showInFinder(reveal, endpoint + "/reveal");
  for (const button of panel.querySelectorAll("[data-copy]")) {
    button.onclick = async () => {
      const values = {
        title: fields.title.value.trim(),
        tag: fields.tag.value.split(/[,，]/).map((s) => s.trim()).filter(Boolean).join(","),
        desc: [prefix(), fields.desc.value.trim()].filter(Boolean).join("\n\n"),
        url: job.url,
      };
      const text = values[button.dataset.copy];
      fallback.hidden = true;
      if (!text) return toast("请先填写" + button.textContent.slice(2));
      try {
        await navigator.clipboard.writeText(text);
        toast("已" + button.textContent);
      } catch {
        fallback.hidden = false;
        fallback.value = text;
        fallback.focus();
        fallback.select();
        toast("浏览器未允许写入剪贴板，已选中文本，请手动复制。");
      }
    };
  }
}
