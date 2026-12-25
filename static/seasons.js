"use strict";

const seasonApi = "/api/biliup/seasons";
const seasonCatalog = (uid) => api(seasonApi + "/catalog?uid=" + uid, "POST");
const seasonLabel = (s) => s.title + (s.sections.length && s.sections.every(x => Number.isInteger(x.count))
  ? " · " + s.sections.reduce((n, x) => n + x.count, 0) + " 个稿件" : "");
const targetLabel = (s) => s.title + " / " + s.section_title;

// Keep a saved selection visible if the account, catalogue or section has changed.
function seasonPicker(host, initial, changed, endpoint) {
  let target = initial || null, ready = !target, generation = 0;
  let clearSuggestions;
  host.closest("form").addEventListener("sourcechange", () => clearSuggestions?.());
  function reset(personal) {
    ++generation;
    clearSuggestions = null;
    ready = !target;
    host.hidden = !personal || !target;
    host.innerHTML = target ? `<div class="writing-row"><span>草稿合集 · ${html(targetLabel(target))}（UID ${target.uid}）</span>
      <button type="button" class="plain">取消选择</button></div>` : "";
    if (target) $("button", host).onclick = () => {
      target = null;
      reset(personal);
      changed();
    };
  }

  async function load(uid) {
    const version = ++generation;
    host.hidden = false;
    host.innerHTML = '<div class="sub">正在读取合集…</div>';
    let items;
    try {
      items = await seasonCatalog(uid);
    } catch (e) {
      if (version !== generation || !host.isConnected) return;
      reset(true);
      host.hidden = false;
      host.insertAdjacentHTML("beforeend", `<div class="writing-row"><span class="sub">合集读取失败 · ${html(e.message)}</span>
        <button type="button" class="plain" data-reload>重新读取</button></div>`);
      $("[data-reload]", host).onclick = () => load(uid);
      changed();
      return;
    }
    if (version !== generation || !host.isConnected) return;
    host.innerHTML = `<div class="edit-style">
      <label>合集（可选）<select name="season_id"><option value="">不加入合集</option></select></label>
      <label>小节<select name="section_id" disabled></select></label>
    </div><div class="sub" role="status"></div>
    <div class="season-suggest" hidden>
      <div class="writing-row">
        <button type="button" class="plain" id="suggest-seasons" aria-describedby="season-privacy">DeepSeek 推荐合集</button>
        <span class="sub" id="season-result" role="status"></span>
      </div>
      <p class="sub" id="season-privacy">点击后会将原视频资料、合集和小节名称、部分已有稿件标题发给 DeepSeek，消耗 API 余额。</p>
      <div class="season-choices"></div>
    </div>`;
    const list = $("select[name=season_id]", host), section = $("select[name=section_id]", host);
    const hint = $(".sub", host);
    for (const item of items) list.add(new Option(seasonLabel(item), item.id));
    const selected = () => items.find(s => s.id === Number(list.value));
    const valid = t => t.uid === uid && items.some(s => s.id === t.season_id && s.title === t.title &&
      s.sections.some(p => p.id === t.section_id && p.title === t.section_title));
    const choices = $(".season-choices", host);
    function markSelection() {
      for (const button of choices.children) {
        const current = ready && target?.uid === uid && target.season_id === button.targetSeason.season_id &&
          target.section_id === button.targetSeason.section_id;
        button.setAttribute("aria-pressed", String(current));
        $(".adopt", button).textContent = current ? "已选" : "采用";
      }
    }
    function choose() {
      const s = selected();
      const part = s?.sections.find(p => p.id === Number(section.value));
      target = part ? { uid, season_id: s.id, section_id: part.id, title: s.title, section_title: part.title } : null;
      ready = !s || !!part;
      hint.textContent = s ? (part ? "投稿成功后尝试加入该小节。若尚在审核，可稍后单独重试。" : "这个合集暂无可用小节。")
        : items.length ? "" : "暂无合集，可先到 B 站创作中心创建。";
      markSelection();
      changed();
    }
    function parts() {
      const s = selected();
      section.replaceChildren();
      for (const p of s?.sections || []) section.add(new Option(p.title, p.id));
      section.disabled = !section.options.length;
      if (section.disabled) section.add(new Option("—", ""));
    }
    list.onchange = () => { parts(); choose(); };
    section.onchange = choose;
    if (items.some(s => s.sections.length)) {
      $(".season-suggest", host).hidden = false;
      const button = $("#suggest-seasons", host), status = $("#season-result", host);
      let refresh = false, attempt = 0;
      clearSuggestions = () => {
        ++attempt;
        refresh = button.disabled = false;
        button.textContent = "DeepSeek 推荐合集";
        status.textContent = "";
        choices.replaceChildren();
      };
      button.onclick = async () => {
        const request = ++attempt;
        const current = () => host.isConnected && version === generation && request === attempt;
        button.disabled = true;
        status.classList.remove("danger");
        status.textContent = "正在匹配已有合集…";
        try {
          const data = await api(endpoint + "/deepseek/seasons?uid=" + uid + "&refresh=" + refresh, "POST");
          if (!current()) return;
          if (!data.matches.every(m => valid(m.target))) {
            throw Error("合集或小节已变化，请点「刷新状态」重新读取。");
          }
          choices.replaceChildren(...data.matches.map(({target: item, reason}) => {
            const card = document.createElement("button");
            card.type = "button";
            card.targetSeason = item;
            card.innerHTML = `<strong>${html(targetLabel(item))}</strong>
              <span class="sub">${html(reason)}</span><span class="adopt"></span>`;
            card.onclick = () => {
              list.value = item.season_id;
              parts();
              section.value = item.section_id;
              choose();
            };
            return card;
          }));
          markSelection();
          status.textContent = [
            data.cached && "本地缓存",
            data.title_only && "仅依据原标题",
            data.matches.length ? "" : "暂无合适合集。" + data.reason,
          ].filter(Boolean).join(" · ");
          refresh = true;
          button.textContent = "DeepSeek 重新推荐";
        } catch (e) {
          if (!current()) return;
          choices.replaceChildren();
          status.classList.add("danger");
          status.textContent = e.message;
        } finally {
          if (current()) button.disabled = false;
        }
      };
    }
    if (target) {
      list.value = target.season_id;
      if (!valid(target)) {
        list.add(new Option("待核对 · " + targetLabel(target), "stale", false, true));
        list.selectedOptions[0].disabled = true;
        hint.textContent = "账号、合集或小节已变化，请重新选择或选「不加入合集」。";
        ready = false;
        changed();
        return;
      }
    }
    parts();
    if (target) section.value = target.section_id;
    choose();
  }
  return { reset, load, value: () => target, ready: () => ready };
}

function showSeasons(account) {
  const uid = account.uid;
  openModal("我的合集", `<div id="season-manager">
    <div class="writing-row"><button type="button" class="plain" data-back>‹ 返回 B 站账号</button>
      <span class="sub">${html(account.nickname)} · UID ${uid}</span>
      <button type="button" class="plain" data-reload>刷新</button></div>
    <div role="status" class="season-message sub"></div>
    <fieldset>
      <div class="edit-style"><label>合集<select name="season_id"></select></label>
        <label>小节<select name="section_id"></select></label></div>
      <div class="season-body"></div>
    </fieldset>
  </div>`);
  const root = $("#season-manager"), content = $(".season-body", root),
    list = $("[name=season_id]", root), part = $("[name=section_id]", root),
    reload = $("[data-reload]", root), message = $(".season-message", root);
  let season, items, order, previous, currentPart;
  const dirty = () => order.some((e, i) => e.id !== previous[i]);
  const section = () => season.sections.find(p => p.id === Number(part.value));
  const discard = () => !order || !dirty() || confirm("放弃未保存的排序？");
  $("[data-back]", root).onclick = () => { if (discard()) showBiliupAccount(); };
  function status(text, error = false) {
    message.textContent = text;
    message.classList.toggle("error", error);
  }
  async function busy(text, work) {
    reload.disabled = $("fieldset", root).disabled = true;
    status(text);
    try {
      await work();
    } catch (e) {
      status(e.message, true);
    } finally {
      reload.disabled = $("fieldset", root).disabled = false;
    }
  }
  function rows() {
    const changed = dirty();
    const videos = order.map((e, i) => {
      const vid = e.bvid || "av" + e.aid;
      return `<li><span class="season-index">${i + 1}</span>
        <div><a href="https://www.bilibili.com/video/${vid}" target="_blank" rel="noreferrer">${html(e.title)}</a>
          <div class="sub">${vid}</div></div>
        <div class="season-actions">
          <button data-move="-1" aria-label="第 ${i + 1} 条上移" ${!i ? "disabled" : ""}>↑</button>
          <button data-move="1" aria-label="第 ${i + 1} 条下移" ${i === order.length - 1 ? "disabled" : ""}>↓</button>
          <button class="plain danger" data-remove ${changed ? "disabled" : ""}>移出</button>
        </div></li>`;
    }).join("");
    $("ol", content).innerHTML = videos;
    $("[data-save]", content).disabled = $("[data-reset]", content).disabled = !changed;
    $("[data-reverse]", content).disabled = order.length < 2;
    $("[data-add]", content).disabled = changed;
    status(changed ? "正在预览新顺序，点击「保存排序」才会同步到 B 站。" : "");
  }
  function render() {
    const p = section();
    currentPart = p?.id;
    order = p ? [...p.episodes] : [];
    previous = order.map(e => e.id);
    if (!p) {
      content.textContent = "当前合集没有可用的小节。";
      return;
    }
    content.innerHTML = `<div class="season-add"><span class="input"><input aria-label="稿件号" placeholder="BV / av 号，多个用逗号分隔"></span>
      <button data-add>加入小节</button></div>
      <div class="writing-row"><strong>${order.length} 个稿件</strong>
        <button class="plain" data-reverse>倒序</button><button class="plain" data-reset>还原</button>
        <button class="primary" data-save>保存排序</button></div>
      <ol></ol><div class="sub">${order.length ? "移出只会解除稿件与小节的关联，视频仍会保留。" : "此小节还没有稿件。"}</div>`;
    rows();
  }
  function display(data, wanted) {
    season = data;
    part.replaceChildren();
    for (const p of season.sections) {
      part.add(new Option(p.title + " · " + p.episodes.length, p.id));
      if (p.id === wanted) part.value = p.id;
    }
    const info = items.find(s => s.id === season.id);
    info.sections = season.sections.map(p => ({count: p.episodes.length}));
    list.selectedOptions[0].textContent = seasonLabel(info);
    render();
  }
  async function load(catalog) {
    const old = Number(list.value), wanted = Number(part.value);
    order = season = null;
    part.replaceChildren();
    content.replaceChildren();
    if (catalog) {
      items = await seasonCatalog(uid);
      list.replaceChildren();
      for (const s of items) list.add(new Option(seasonLabel(s), s.id));
      if (items.some(s => s.id === old)) list.value = old;
    }
    if (!list.value) return status("还没有合集，请先在 B 站创作中心创建。");
    display(await api(seasonApi + "/" + list.value + "?uid=" + uid, "POST"), wanted);
    status("");
  }
  reload.onclick = () => { if (discard()) busy("正在读取合集…", () => load(true)); };
  list.onchange = () => {
    if (!discard()) list.value = season.id;
    else busy("正在读取小节…", () => load(false));
  };
  part.onchange = () => {
    if (discard()) render();
    else part.value = currentPart;
  };
  function submit(change, description) {
    const p = section();
    if (!confirm(`UID ${uid} · ${season.title} / ${p.title}\n${description}`)) return;
    busy("正在同步并核对结果…", async () => {
      const data = await api(seasonApi + "/" + season.id + "/edit", "POST", {uid, section_id: p.id, ...change});
      display(data, p.id);
      status("已同步到 B 站。");
    });
  }
  content.onclick = (event) => {
    const button = event.target.closest("button");
    if (!button) return;
    const i = Array.from($("ol", content).children).indexOf(button.closest("li"));
    if (button.hasAttribute("data-add")) {
      const vids = $("input", content).value.trim().split(/[\s,，]+/).filter(Boolean);
      if (!vids.length || vids.length > 50 || new Set(vids).size !== vids.length ||
          !vids.every(v => /^(BV[0-9a-zA-Z]{10}|av[1-9]\d{0,18})$/.test(v)))
        return status("请填写 1–50 个不重复的 BV 号或 av 号。", true);
      submit({action: "add", vids}, "确认加入以下稿件？\n" + vids.join("、"));
    } else if (button.hasAttribute("data-remove")) {
      submit({action: "remove", episode_id: order[i].id}, "确认移出《" + order[i].title + "》？视频仍会保留。");
    } else if (button.hasAttribute("data-save")) {
      submit({action: "sort", previous, order: order.map(e => e.id)}, "确认将当前顺序同步到 B 站？");
    } else {
      if (button.hasAttribute("data-reset")) order = [...section().episodes];
      else if (button.hasAttribute("data-reverse")) order.reverse();
      else if (button.dataset.move) {
        const to = i + Number(button.dataset.move);
        [order[i], order[to]] = [order[to], order[i]];
      }
      rows();
    }
  };
  reload.click();
}
