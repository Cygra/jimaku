"use strict";

// One ephemeral rehearsal per detail page. No account, write endpoint or real receipt.
let simulation = null;
const scenarios = {
  success: "正常送审",
  checking: "预检失败",
  uploading_cover: "封面上传失败",
  uploading: "成片上传中断",
  retry: "网络中断后换线成功",
  unknown: "送审结果未知",
  pending: "送审成功，加入合集失败",
};

async function enterSimulation(j) {
  if (publishing(j) || j.status !== "done") return;
  const draft = j.bilibili?.draft;
  const categories = [{tid: 21, label: "生活 · 日常"}, {tid: 240, label: "汽车 · 摩托车"}];
  if (draft?.tid && !categories.some(c => c.tid === draft.tid))
    categories.push({tid: draft.tid, label: "原草稿分区 · " + draft.tid});
  simulation = {
    id: j.id, total: j.export_size || 64 * 1024 ** 2, account: {uid: 1}, categories,
    catalog: [{id: 1, title: "示例合集", sections: [{id: 1, title: "正片"}, {id: 2, title: "花絮"}]}],
    draft: {...draft, title: draft?.title || [...(j.title || "测试稿件")].slice(0, 70).join(""),
      tid: draft?.tid || 21, tag: draft?.tag || "字幕,日语", season: null},
    scenario: "success", record: null,
  };
  drawDetail();
  await publicationEditor(j, simulation);
}
function stopSimulation() {
  simulation = null;
  if (currentJobId()) drawDetail();
}
function simulationOptions(demo) {
  return `<div class="demo-options">
    <strong>模拟账号 · 不会实际上传或修改草稿</strong>
    <label>模拟结果<select id="scenario">${Object.entries(scenarios).map(([k, name]) =>
      `<option value="${k}" ${k === demo.scenario ? "selected" : ""}>${name}</option>`).join("")}</select></label>
  </div>`;
}
function setupSimulationForm(form, j, selected) {
  for (const node of form.querySelectorAll("#manual-post, #suggest-copy, #suggest-status, #show-source, #translate-desc, .writing-field:first-of-type .sub, .cover-actions, .cover-actions + .sub")) node.hidden = true;
  $("#suggest-copy", form).closest(".writing-field").querySelector(".sub").hidden = true;
  $(".bili-account", form).textContent = "Debug · 使用示例分区和合集，可在本页演练查询、重试和删稿。";
  $("#publish", form).textContent = "开始模拟";
  $("#precheck", form).textContent = "模拟预检";
  $('button[type="submit"]', form).textContent = "暂存模拟草稿";
  $("#cover-status", form).textContent = "使用本机预览图模拟上传";
  $("#cover-preview", form).innerHTML = `<img alt="模拟封面" src="${j.poster ? url(j) + "/poster" : "/shonan.webp"}">`;
  selected("demo", true);
}
async function simulateAction(demo, form, data, publish, preview) {
  if (demo !== simulation) return;
  demo.scenario = $("#scenario", form).value;
  if (preview) return toast(demo.scenario === "checking" ? "模拟预检失败，请重新选择分区" : "模拟预检通过，未连接 B 站");
  if (publish && demo.scenario === "pending" && !data.season) return toast("请先选中示例合集和小节");
  demo.draft = data;
  modal.close();
  if (!publish) {
    demo.record = {state: "draft", draft: data};
    drawDetail();
    return toast("已暂存模拟草稿，退出模拟后清除");
  }
  const b = demo.record = {provider: "biliup", draft: data, total: demo.total, events: []};
  const current = () => simulation === demo && demo.record === b;
  function step(state, props = {}) {
    if (!current()) return;
    b.events.push({step: props.season_state || state, at: Date.now() / 1000});
    Object.assign(b, {state}, props);
    drawDetail();
  }
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  step("waiting");
  $("#bili-panel").scrollIntoView({block: "nearest"});
  await sleep(600);
  for (const [stage, error] of [["checking", "分区已失效，请重新选择。"], ["uploading_cover", "封面上传失败，请检查图片。"]]) {
    if (!current()) return;
    step(stage);
    await sleep(1050);
    if (demo.scenario === stage) return step("failed", {failed_at: stage, error});
  }
  step("uploading", {percent: 0, line: "tx"});
  for (let percent = 2; percent <= 100; percent += 2) {
    await sleep(145);
    if (!current()) return;
    b.percent = percent;
    drawDetail();
    if (percent === 46) {
      if (demo.scenario === "uploading")
        return step("failed", {failed_at: "uploading", error: "模拟网络中断，尚未送审。请检查后重试。"});
      if (demo.scenario === "retry" && !b.attempt) {
        step("uploading", {attempt: 2, line: "bda2", percent: 0});
        percent = 0;
      }
    }
  }
  step("merging");
  await sleep(900);
  step("submitting");
  await sleep(1200);
  if (demo.scenario === "unknown")
    return step("unknown", {failed_at: "submitting", error: "模拟送审结果未知。实际投稿时需先在创作中心核对，避免重复提交。"});
  step("submitted");
  if (data.season) {
    step("submitted", {season_state: "adding"});
    await sleep(1000);
    step("submitted", {season_state: demo.scenario === "pending" ? "pending" : "joined"});
  }
}

function simulationCommand(op, j) {
  const demo = simulation;
  if (op === "bilibili") return publicationEditor(j, demo);
  if (op === "stop-demo") demo.record = {state: "draft", draft: demo.draft};
  if (op === "review") $("#bili-review").textContent = "模拟审核通过 · 未实际投稿";
  if (op === "join-season") demo.record.season_state = "joined";
  if (op === "delete-remote" && confirm("删除本页模拟稿件？不会操作真实账号。")) {
    demo.record.state = "deleted";
    demo.record.season_state = null;
  }
  drawDetail();
}
