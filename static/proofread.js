"use strict";

// Keep the surrounding sentence readable, especially when one name changes.
function highlightCorrection(original, replacement) {
  const a = Array.from(original), b = Array.from(replacement);
  let start = 0, end = 0;
  const limit = Math.min(a.length, b.length);
  while (start < limit && a[start] === b[start]) start++;
  while (end < limit - start && a.at(-end - 1) === b.at(-end - 1)) end++;
  return [a, b].map((chars) => {
    const cut = chars.length - end;
    return html(chars.slice(0, start).join("")) +
      "<mark>" + html(chars.slice(start, cut).join("")) + "</mark>" +
      html(chars.slice(cut).join(""));
  });
}

// Keep all suggestions local to this editor. Only the existing render action saves edits.
function proofreader(job, items, rows) {
  const panel = $("#proofread"),
    run = $("#proof-run", panel),
    status = $("#proof-status", panel),
    tools = $("#proof-tools", panel),
    list = $("#proof-list", panel),
    all = $("#proof-all", panel),
    apply = $("#proof-apply", panel),
    undo = $("#proof-undo", panel);
  const keys = job.language === "ja" ? ["ja"] : ["ja", "zh"];
  const field = (i, key) => $('[data-lang="' + key + '"]', rows[i]);
  const read = (i) => Object.fromEntries(keys.map((key) => [key, field(i, key).value]));
  const matches = (i, snapshot) => keys.every((key) => field(i, key).value === snapshot[key]);
  const write = (i, values) => {
    for (const key of keys) field(i, key).value = values[key];
  };
  let choices = [], last = [], running = false, stop = false;
  function update() {
    const pending = choices.filter((x) => !x.input.disabled);
    const selected = pending.filter((x) => x.input.checked).length;
    tools.hidden = !choices.length && !last.length;
    undo.hidden = !last.length;
    all.checked = !!pending.length && selected === pending.length;
    all.indeterminate = selected > 0 && selected < pending.length;
    all.disabled = !pending.length;
    apply.disabled = !selected;
    apply.textContent = "采用所选" + (selected ? " (" + selected + ")" : "");
  }
  function label(entry, text) {
    entry.input.disabled = true;
    entry.input.checked = false;
    entry.state.textContent = text;
  }
  all.onchange = () => {
    for (const { input } of choices) if (!input.disabled) input.checked = all.checked;
    update();
  };
  apply.onclick = () => {
    const adopted = [];
    for (const entry of choices) {
      if (!entry.input.checked || entry.input.disabled) continue;
      if (!matches(entry.i, entry.before)) {
        label(entry, "本句已编辑，跳过");
        continue;
      }
      write(entry.i, entry.after);
      adopted.push(entry);
      label(entry, "已采用");
    }
    if (adopted.length) last = adopted;
    toast(adopted.length ? "已写入 " + adopted.length + " 句，重新导出后才会保存。" : "本句已有改动，请重新校对。");
    update();
  };
  undo.onclick = () => {
    for (const entry of last) {
      if (!matches(entry.i, entry.after)) {
        label(entry, "本句已编辑，保留修改");
        continue;
      }
      write(entry.i, entry.before);
      entry.input.disabled = false;
      entry.state.textContent = "";
    }
    last = [];
    update();
  };
  function append(i, before, change) {
    const after = { ...before };
    const diff = keys.filter((k) => change[k] && change[k] !== before[k]);
    if (!diff.length) return;
    const card = document.createElement("div");
    card.className = "proof-card";
    card.innerHTML = `
      <div class="proof-head">
        <input type="checkbox" aria-label="选择第 ${i + 1} 句">
        <button class="plain" data-seek="${items[i].start}">${clock(items[i].start / 1000)}</button>
        <span>第 ${i + 1} 句</span><strong></strong>
      </div>
      <label>${diff.map((key) => {
        after[key] = change[key];
        const [oldText, newText] = highlightCorrection(before[key], change[key]);
        return `<span lang="${key === "ja" ? "ja" : "zh-CN"}"><del>${oldText}</del><ins>${newText}</ins></span>`;
      }).join("")}<span class="sub">${html(change.reason)}</span></label>`;
    const input = $("input", card);
    input.id = "proof-choice-" + i;
    $("label", card).htmlFor = input.id;
    input.onchange = update;
    choices.push({ i, input, before, after, state: $("strong", card) });
    list.append(card);
  }
  run.onclick = async () => {
    if (running) {
      stop = true;
      run.disabled = true;
      run.textContent = "本批结束后停止";
      return;
    }
    if (choices.some((x) => x.input.checked) && !confirm("重新校对会清空未采用的选择，继续吗？")) return;
    const snapshot = rows.map((_, i) => read(i));
    choices = [];
    last = [];
    list.replaceChildren();
    update();
    running = true;
    stop = false;
    run.textContent = "停止校对";
    status.classList.remove("danger");
    let completed = 0, description = false;
    try {
      for (let start = 0; start < snapshot.length; start += 48) {
        const lines = snapshot.slice(start, start + 48);
        status.textContent = `正在校对第 ${start + 1}–${start + lines.length} 句，共 ${snapshot.length} 句`;
        const result = await api(url(job) + "/proofread", "POST", { start, lines });
        if (!panel.isConnected) return;
        description = result.description;
        for (const [number, change] of Object.entries(result.changes)) {
          const i = Number(number) - 1;
          append(i, snapshot[i], change);
        }
        completed += lines.length;
        update();
        if (stop) break;
      }
      const prefix = completed < snapshot.length ? "已停止，" : "";
      status.textContent = prefix + `已检查 ${completed} 句，${choices.length} 条建议。` +
        (description ? "" : "未缓存简介，已结合标题和字幕校对。");
    } catch (e) {
      status.classList.add("danger");
      status.textContent = `已完成 ${completed} 句。` + e.message + " 已完成的批次可以复用。";
    } finally {
      running = false;
      run.disabled = false;
      run.textContent = "智能校对";
    }
  };
}
