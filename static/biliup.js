"use strict";

// The same widget runs in the account dialog and in a draft. Never replace the draft DOM.
function biliupAccount(root, onChange = () => {}) {
  const base = "/api/biliup";
  let generation = 0;
  let timer;
  function render(state, error = "") {
    if (!root.isConnected) return;
    const { installed, account, saved, session, qr, activity } = state;
    const busy = !session && activity;
    const activityLabel = {check: "正在验证账号", publish: "投稿中", precheck: "正在预检稿件",
      review: "正在查询审核状态", delete: "正在删除稿件", seasons: "正在处理合集", categories: "正在读取分区"};
    const name = account ? html(account.nickname || "已登录") + " · UID " + account.uid : "";
    const label = !installed ? "未安装 biliup" : session ? "等待扫码确认" :
      busy ? [activityLabel[activity], name].filter(Boolean).join(" · ") :
      error ? "账号验证失败" : account ? name :
      saved ? "登录待验证" : "未登录";
    const message = busy ? "" : error || state.error;
    const action = (id, name, primary = false) =>
      `<button type="button" class="${primary ? "primary" : "plain"}" data-account="${id}">${name}</button>`;
    root.innerHTML = `
      <div class="writing-row">
        <strong>${label}</strong>
        ${busy ? '<span class="live-dot" aria-hidden="true"></span>' : session ? action("cancel", "取消扫码") : installed ?
          (saved ? action("check", "刷新状态") : "") +
          action("login", account ? "切换账号" : "扫码登录", !account) +
          (saved ? action("logout", "退出登录") : "") : action("reload", "重新检测")}
      </div>
      ${session ? `<div class="bili-qr">
        ${qr ? `<img width="204" height="204" src="${base}/qr/${session}" alt="B 站登录二维码">` :
        '<span class="sub">正在准备二维码…</span>'}
        <div>用哔哩哔哩 App 扫码，并在手机上确认登录</div>
      </div>` : ""}
      ${message ? `<p class="error" role="alert">${html(message)}</p>` : ""}
      <p class="sub">${busy ? "操作完成后会自动更新状态，期间无法切换或退出账号。" : !installed ?
        "个人账号扫码需在项目目录运行 <code>./scripts/install-biliup.sh</code>。仍可保存草稿或手动投稿。" :
        "由第三方工具 biliup 登录，凭据仅保存在本机。扫码不会上传视频或提交稿件。"}</p>`;
    const img = $("img", root);
    if (img) img.onerror = () => { img.hidden = true; };
    if (session || busy) {
      timer = setTimeout(() => update("poll", state), 1100);
    }
    root.onclick = (event) => {
      const op = event.target.closest("[data-account]")?.dataset.account;
      if (!op) return;
      if (op === "logout" && !confirm("清除本机的 biliup 登录凭据？已安排的个人投稿将无法使用此账号。")) return;
      update(op, state);
    };
    onChange(!session && !busy && !error && installed ? account : null);
  }

  async function update(op, previous = {}) {
    if (!root.isConnected) return;
    const version = ++generation;
    clearTimeout(timer);
    if (op !== "poll") {
      root.querySelectorAll("button").forEach((b) => { b.disabled = true; });
      onChange(null);
    }
    try {
      let state;
      if (["reload", "poll"].includes(op)) {
        state = await api(base);
        if (op === "reload" && state.saved && state.installed && !state.session && !state.activity) {
          previous = state;
          state = await api(base + "/check", "POST");
        }
      } else {
        const suffix = op === "cancel" ? "?session=" + previous.session : "";
        state = await api(base + "/" + op + suffix, "POST");
      }
      if (version !== generation || !root.isConnected) return;
      if (op === "poll" && state.session && state.session === previous.session &&
          state.qr === previous.qr && (!state.qr || $("img", root)?.naturalWidth)) {
        timer = setTimeout(() => update("poll", state), 1100);
        return;
      }
      render(state);
    } catch (e) {
      const latest = await api(base).catch(() => ({...previous, activity: null}));
      if (version === generation) render(latest, e.message);
    }
  }
  root.innerHTML = '<span class="sub" role="status">正在检查 B 站账号…</span>';
  update("reload");
}

function showBiliupAccount() {
  openModal("B 站账号", `<div class="bili-account"></div>
    <a class="btn" id="my-seasons" href="#seasons">管理合集 ${icon("right")}</a>`);
  $("#my-seasons", body).onclick = () => {
    modal.close();
    if (location.hash === "#seasons") seasonsPage($("#seasons-page"));
  };
  biliupAccount($(".bili-account", body));
}
