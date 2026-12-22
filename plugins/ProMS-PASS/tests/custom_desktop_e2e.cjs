/* Runs against verify_custom_desktop.py. Uses visible React forms for all input
 * changes. API reads only observe jobs/results and verify persisted state. */
const { chromium } = require(
  process.env.PROMS_PLAYWRIGHT_MODULE || "playwright",
);
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const connection = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const out = connection.output;
const f = connection.fixtures;
const report = process.argv.includes("--remaining")
  ? JSON.parse(
      fs.readFileSync(path.join(out, "react-verification.json"), "utf8"),
    )
  : { scope: connection.scope, modules: {}, checks: [], errors: [] };
delete report.error;
delete report.status;
report.errors = [];
let browser, page, view, currentModule, catalog;
const save = () =>
  fs.writeFileSync(
    path.join(out, "react-verification.json"),
    JSON.stringify(report, null, 2),
  );
const readApi = (name, body) =>
  page.evaluate(
    async ({ name, body }) => {
      const response = await fetch("/api/" + name, {
        method: body === undefined ? "GET" : "POST",
        headers: {
          "X-ProMS-Token": sessionStorage.getItem("proms-token"),
          "Content-Type": "application/json",
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      return result;
    },
    { name, body },
  );
const fill = (label, value, scope = view) =>
  scope.getByLabel(label, { exact: true }).fill(String(value));
const select = (label, value, scope = view) =>
  scope.getByLabel(label, { exact: true }).selectOption(value);
async function openFiles() {
  await page.getByRole("button", { name: "组学数据分析", exact: true }).click();
  await page.getByRole("tab", { name: "文件与专项绘图", exact: true }).click();
}
async function chooseModule(key) {
  currentModule = catalog.modules.find((m) => m.key === key);
  await openFiles();
  await view
    .getByRole("button", { name: currentModule.label, exact: true })
    .click();
  await view
    .locator(".custom-form-area h2")
    .filter({ hasText: currentModule.label })
    .waitFor();
}
async function drawSettings() {
  for (const [key, value] of [
    ["dpi", "96"],
    ["width_in", "7"],
    ["height_in", "5"],
  ]) {
    const p = currentModule.parameters.find((p) => p.key === key);
    if (p) await fill(p.label, value);
  }
}
async function check() {
  const promise = page.waitForResponse((r) =>
    r.url().endsWith("/api/custom/check"),
  );
  await view.getByRole("button", { name: "检查与预览", exact: true }).click();
  const response = await promise;
  const result = await response.json();
  if (!response.ok()) throw Error(result.error);
  await view.locator(".custom-check").waitFor();
  return result;
}
async function awaitJob(id) {
  const deadline = Date.now() + 180000;
  while (Date.now() < deadline) {
    const p = await readApi("progress");
    if (p.job?.id === id && p.job.status !== "running" && p.job.task_id)
      return p.job;
    await page.waitForTimeout(200);
  }
  throw Error("job timed out");
}
async function run(key, prepared = false) {
  if (report.modules[key]?.status === "passed") return;
  if (!prepared) {
    const r = await check();
    assert.equal(r.valid, true, r.summary);
  }
  const pending = page.waitForResponse((r) =>
    r.url().endsWith("/api/custom/run"),
  );
  await view.getByRole("button", { name: "开始分析", exact: true }).click();
  const response = await pending;
  const started = await response.json();
  if (!response.ok()) throw Error(started.error);
  const job = await awaitJob(started.id);
  assert.equal(job.status, "complete", JSON.stringify(job));
  const tasks = await readApi("tasks");
  const task = tasks.find((t) => t.id === job.task_id);
  assert(task);
  assert.equal(task.has_custom_config, true);
  assert(task.records.length > 0);
  await view.getByRole("button", { name: "查看结果", exact: true }).click();
  await page.getByRole("heading", { name: "结果图集", exact: true }).waitFor();
  await page.getByRole("table", { name: "结果数据", exact: true }).waitFor();
  if (task.figures.length) {
    await page.locator(".results-layout img").first().waitFor();
    assert(
      await page
        .locator(".results-layout img")
        .first()
        .evaluate((img) => img.complete && img.naturalWidth > 0),
    );
  }
  report.modules[key] = {
    status: "passed",
    task: task.id,
    figures: task.figures.length,
    records: task.records.length,
  };
  save();
  console.log("PASS UI + runner + result view:", key);
  await openFiles();
}
async function matrix() {
  await fill("矩阵文件", f.matrix);
  await select("工作表", "定量数据");
  await fill("表头行", 2);
  await select("特征编号列", "ID");
  await select("标签列", "Label");
  await select("矩阵尺度", "原始强度");
  await fill("实验组名称", "处理");
  await fill("对照组名称", "对照");
  for (let i = 1; i <= 6; i++) {
    await select("样本列 " + i, "S" + i);
    await fill("样本名称 " + i, "样本" + i);
    await select("样本分组 " + i, i <= 3 ? "处理" : "对照");
    await select("绘图顺序 " + i, [3, 2, 1, 6, 5, 4][i - 1].toString());
  }
}
async function main() {
  browser = await chromium.launch({ channel: "msedge", headless: true });
  page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  page.setDefaultTimeout(20000);
  page.on("pageerror", (e) => report.errors.push(e.message));
  let legacyRequests = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/api/legacy")) legacyRequests++;
  });
  await page.goto(connection.url);
  await page.getByRole("button", { name: "组学数据分析", exact: true }).click();
  await page.getByRole("tab", { name: "整理与分析流程", exact: true }).click();
  await fill("蛋白组 Excel", f.protein, page.locator(".page-analysis"));
  await fill("上调 FC 阈值", "1.8", page.locator(".page-analysis"));
  await page
    .locator(".preset-toolbar .draft-state")
    .filter({ hasText: "配置已保存" })
    .first()
    .waitFor();
  view = page.locator(".omics-files-holder");
  catalog = await readApi("custom/catalog", {});
  await chooseModule("protein_pca");
  await matrix();
  await drawSettings();
  await view
    .locator(".draft-state")
    .filter({ hasText: "配置已保存" })
    .waitFor();
  await page.reload();
  await view.locator(".custom-form-area h2").waitFor();
  assert.equal(
    await view.getByLabel("矩阵文件", { exact: true }).inputValue(),
    f.matrix,
  );
  await page.getByRole("button", { name: "组学数据分析", exact: true }).click();
  await page.getByRole("tab", { name: "整理与分析流程", exact: true }).click();
  assert.equal(
    await page.getByLabel("蛋白组 Excel", { exact: true }).inputValue(),
    f.protein,
  );
  assert.equal(
    await page.getByLabel("上调 FC 阈值", { exact: true }).inputValue(),
    "1.8",
  );
  await openFiles();
  report.checks.push(
    "Omics/custom input and parameters isolated; page, module, sample mapping and drafts restore on refresh",
  );
  assert.equal(await view.locator('textarea[aria-label*="JSON"]').count(), 0);
  let result = await check();
  assert.equal(result.details.samples[0], "样本3");
  await page.screenshot({ path: path.join(out, "matrix-configured.png") });
  await run("protein_pca", true);
  // The UI's explicit copy action initializes other independent chart inputs.
  await view.getByText("显式复制本图导入设置", { exact: true }).click();
  for (const target of catalog.modules.filter(
    (m) => m.kind === "matrix" && m.key !== "protein_pca",
  )) {
    await select("复制目标图形", target.key);
    await view
      .getByRole("button", { name: "复制文件与导入规则", exact: true })
      .click();
  }
  for (const m of catalog.modules.filter(
    (m) => m.kind === "matrix" && m.key !== "protein_pca",
  )) {
    await chooseModule(m.key);
    assert.equal(
      await view.getByLabel("矩阵文件", { exact: true }).inputValue(),
      f.matrix,
    );
    if (m.key.includes("heatmap_")) {
      await select("FC 列", "Ratio");
      await select("P 值列", "P");
      await select("FC 尺度", "FC");
      await select("输入 FC 比较方向", "处理/对照");
    }
    await drawSettings();
    await run(m.key);
  }
  for (const key of ["volcano", "acetyl_volcano"]) {
    await chooseModule(key);
    await fill("FC/P 表文件", f.matrix);
    await select("工作表", "定量数据");
    await fill("表头行", 2);
    await select("编号列", "ID");
    await select("标签列", "Label");
    await select("FC 列", "Ratio");
    await select("P 值列", "P");
    await select("FC 尺度", "FC");
    await select("输入 FC 比较方向", "对照组/实验组");
    await drawSettings();
    await run(key);
  }
  for (const key of ["go_bubble", "kegg_bubble"]) {
    await chooseModule(key);
    await fill("富集表文件", f.chart);
    await select("富集表工作表", key === "go_bubble" ? "Up" : "Down");
    await fill("方向／集合名称", key === "go_bubble" ? "Up" : "Down");
    await select("选图方式", key === "go_bubble" ? "指定通路 ID" : "每类前 N");
    await drawSettings();
    result = await check();
    assert(result.terms.length > 0);
    if (key === "go_bubble")
      await view
        .getByRole("checkbox", {
          name: "选择通路 " + result.terms[0].term_id,
          exact: true,
        })
        .check();
    if (key === "go_bubble") {
      result = await check();
      assert.equal(result.valid, true);
    }
    await run(key, true);
  }
  for (const key of [
    "nine_quadrant",
    "gene_venn",
    "composition",
    "de_bar",
    "de_venn",
  ]) {
    await chooseModule(key);
    for (const item of currentModule.inputs)
      await fill(
        item.label,
        item.key === "preprocess_dir" ? f.joint_protein : f.joint_acetyl,
      );
    await drawSettings();
    await run(key);
  }
  await chooseModule("site_count");
  await fill(currentModule.inputs[0].label, f.sites);
  await run("site_count");
  await chooseModule("site_volcano");
  await fill(currentModule.inputs[0].label, f.site_dir);
  await drawSettings();
  await run("site_volcano");
  await chooseModule("external_venn");
  for (let i = 0; i < 2; i++) {
    const role = i ? "第二表" : "第一表";
    await fill(role + "文件", f.venn[i]);
    await select(role + "工作表", "实际编号");
    await fill(role + "表头行", 2);
    await select(role + "编号列", "Identifier");
  }
  await drawSettings();
  await run("external_venn");
  for (const key of [
    "enzyme_coverage",
    "enzyme_scatter_protein",
    "enzyme_scatter_acetyl",
  ]) {
    await chooseModule(key);
    await fill(
      currentModule.inputs[0].label,
      key === "enzyme_coverage" ? f.coverage : f.enzyme,
    );
    await drawSettings();
    await run(key);
  }
  await chooseModule("david_enrichment");
  await fill("集合名称", "合成前景");
  await select("物种", "Homo sapiens");
  await select("提交编号类型", "ENTREZ_GENE_ID");
  await fill("前景文件", f.lists);
  await select("前景工作表", "编号");
  await fill("前景表头行", 2);
  await select("前景编号列", "1: GeneID");
  await select("背景方式", "file");
  await select("背景输入方式", "paste");
  await fill("背景编号列表", "7157 1956");
  result = await check();
  assert.equal(result.valid, false);
  assert.deepEqual(result.david.background_missing, ["5290"]);
  await fill("背景编号列表", "7157 1956 5290 1000");
  result = await check();
  assert.equal(result.valid, true);
  assert.equal(
    await view.getByLabel("实际提交前景列表", { exact: true }).inputValue(),
    "7157\n1956\n5290",
  );
  await fill("DAVID 注册邮箱", "fixture@example.invalid");
  await view
    .getByRole("checkbox", {
      name: "确认将以上实际前景和背景提交至 DAVID 在线服务",
      exact: true,
    })
    .check();
  await page.screenshot({ path: path.join(out, "david-offline-fixture.png") });
  await run("david_enrichment", true);
  report.checks.push(
    "DAVID file/sheet/column foreground + pasted independent background, issues, actual lists; OFFLINE injected interface fixture only",
  );
  assert.equal(legacyRequests, 0);
  assert.deepEqual(report.errors, []);
  report.checks.push(
    "All 26 custom modules completed via React forms; registered results viewed; no legacy request and no JSON editor",
  );
  await page.setViewportSize({ width: 1080, height: 800 });
  await chooseModule("protein_heatmap_six");
  await page.screenshot({ path: path.join(out, "custom-1080.png") });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 2,
    ),
    false,
  );
  report.checks.push("1080px layout has no page-level horizontal overflow");
  report.status = "passed";
  save();
  console.log("ALL CUSTOM REACT MODULES PASSED");
}
main()
  .catch(async (e) => {
    report.status = "failed";
    report.error = e.stack;
    save();
    if (page)
      await page
        .screenshot({ path: path.join(out, "react-failure.png") })
        .catch(() => {});
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    if (browser) await browser.close();
  });
