/* Actual React form operations. API calls below are read-only observations. */
const { chromium } = require(
  process.env.PROMS_PLAYWRIGHT_MODULE || "playwright",
);
const fs = require("node:fs"),
  path = require("node:path"),
  assert = require("node:assert/strict"),
  crypto = require("node:crypto");
const c = JSON.parse(fs.readFileSync(process.argv[2], "utf8")),
  root = c.output,
  f = c.fixtures;
const report = { scope: c.scope, modules: {}, checks: [] };
let browser, page, view, batch;
const read = (name, body) =>
  page.evaluate(
    async ({ name, body }) => {
      const r = await fetch("/api/" + name, {
        method: body === undefined ? "GET" : "POST",
        headers: {
          "X-ProMS-Token": sessionStorage.getItem("proms-token"),
          "Content-Type": "application/json",
        },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const result = await r.json();
      if (!r.ok) throw Error(result.error);
      return result;
    },
    { name, body },
  );
const fill = (label, v, scope = view) =>
  scope.getByLabel(label, { exact: true }).fill(String(v));
const select = (label, v, scope = view) =>
  scope.getByLabel(label, { exact: true }).selectOption(v);
const waitResponse = (name) =>
  page.waitForResponse((r) => r.url().endsWith("/api/" + name));
async function job(id) {
  for (let i = 0; i < 1200; i++) {
    const { job } = await read("progress");
    if (job?.id === id && job.status !== "running" && job.task_id) return job;
    await page.waitForTimeout(150);
  }
  throw Error("job timed out");
}
async function check() {
  const p = waitResponse("custom/check");
  await view.getByRole("button", { name: "检查与预览", exact: true }).click();
  const r = await p,
    v = await r.json();
  assert(r.ok(), JSON.stringify(v));
  assert(v.valid, JSON.stringify(v));
  return v;
}
async function matrix(count) {
  await fill("输入文件", f.matrix);
  await select("工作表", "Measurements");
  await fill("表头行", 2);
  await select("编号列", "ID");
  await select("标签列", "Label");
  for (let i = 1; i <= count; i++) {
    await view.getByLabel("使用样本列 S" + i, { exact: true }).check();
    await fill(`S${i} 样本名称`, "Instrument " + i);
    await fill(
      `S${i} 分组`,
      count === 4
        ? i <= 2
          ? "Batch A"
          : "Batch B"
        : i <= 3
          ? "Batch A"
          : i <= 6
            ? "Batch B"
            : "Batch C",
    );
  }
}
async function run(key) {
  await check();
  const p = waitResponse("custom/run");
  await view.getByRole("button", { name: "开始绘图", exact: true }).click();
  const response = await p,
    started = await response.json();
  assert(response.ok(), JSON.stringify(started));
  const done = await job(started.id);
  assert.equal(done.status, "complete", JSON.stringify(done));
  const task = (await read("tasks")).find((t) => t.id === done.task_id);
  assert(task?.figures.length > 0);
  assert.equal(task.custom_scope, "general");
  const inline = view.getByRole("complementary", {
    name: "绘图结果预览",
    exact: true,
  });
  await inline.locator("img").waitFor();
  await page.waitForFunction(() =>
    [
      ...document.querySelectorAll(
        ".custom-page-holder .custom-inline-results img",
      ),
    ].some((img) => img.complete && img.naturalWidth > 0),
  );
  const shown = await inline.locator("img").getAttribute("src");
  assert(
    new URL(shown, c.url).searchParams.get("task") === task.id,
    "Inline preview must show this new task",
  );
  assert(!/(蛋白|乙酰|DAVID|富集)/.test(await inline.innerText()));
  if (key === "generic_pca" || key === "generic_volcano")
    await page.screenshot({ path: path.join(root, "inline-" + key + ".png") });
  assert(
    task.figures.every(
      (x) => !/(蛋白|乙酰|DAVID|富集)/.test(x.display_title || x.title),
    ),
  );
  await view.getByRole("button", { name: "查看结果", exact: true }).click();
  await page.locator(".results-layout img").first().waitFor();
  await page.waitForFunction(() =>
    [...document.querySelectorAll(".results-layout img")].some(
      (img) => img.complete && img.naturalWidth > 0,
    ),
  );
  await page.getByRole("table", { name: "结果数据", exact: true }).waitFor();
  report.modules[key] = {
    status: "passed",
    inline_preview: "automatically shown without opening results",
    task: task.id,
    figures: task.figures.length,
    folder: task.folder,
  };
  await page
    .getByRole("button", { name: "自定义数据分析", exact: true })
    .click();
}
async function history(task) {
  await batch.getByRole("tab", { name: "运行与结果", exact: true }).click();
  await batch
    .getByRole("button", { name: "刷新批次历史", exact: true })
    .click();
  const h = (await read("batch/history", {})).find((h) => h.task === task);
  assert(h);
  await select("批次历史", h.id, batch);
}
async function start(label) {
  const p = waitResponse("batch/run");
  await batch.getByRole("button", { name: label, exact: true }).click();
  const response = await p,
    v = await response.json();
  assert(response.ok(), JSON.stringify(v));
  return job(v.id);
}
const step = (j, row, key) =>
  j.batch.rows[row].steps.find((s) => s.stage === key && s.run_dir);
async function main() {
  browser = await chromium.launch({ channel: "msedge", headless: true });
  page = await browser.newPage({ viewport: { width: 1560, height: 1000 } });
  page.setDefaultTimeout(25000);
  const errors = [];
  let legacy = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.url().endsWith("/api/legacy")) legacy++;
  });
  await page.goto(c.url);
  await page
    .getByRole("button", { name: "自定义数据分析", exact: true })
    .click();
  view = page.locator(".custom-page-holder");
  await view.locator(".custom-form-area h2").waitFor();
  const catalog = await read("custom/catalog", { scope: "general" });
  assert.equal(catalog.modules.length, 9);
  const omicsBefore = (await read("custom/catalog", { scope: "omics" })).draft;
  for (const m of catalog.modules) {
    await view.getByRole("button", { name: m.label, exact: true }).click();
    if (m.parameters.some((p) => p.key === "samples"))
      await matrix(m.key === "generic_pca" ? 4 : 8);
    else if (m.key === "generic_volcano") {
      await fill("输入文件", f.matrix);
      await select("工作表", "Measurements");
      await fill("表头行", 2);
      await select("编号列", "ID");
      await select("标签列", "Label");
      await select("FC 列", "Ratio");
      await select("P 值列", "Probability");
    } else if (m.key === "generic_venn") {
      for (const [role, p] of [
        ["A", f.a],
        ["B", f.b],
      ]) {
        await fill(`集合 ${role} 输入文件`, p);
        await select(`集合 ${role} 编号列`, "ID");
        await fill(`集合 ${role} 名称`, "Set " + role);
      }
    } else {
      await fill("输入文件", f.xy);
      await select(
        m.key === "generic_bar" ? "分类列（X）" : "X 数值列",
        m.key === "generic_bar" ? "Category" : "X",
      );
      await select("Y 数值列", "Y");
      await select("标签列", "Label");
    }
    await fill("PNG 分辨率", "96");
    await fill("图标题", "General " + m.key);
    assert(
      !/(蛋白|乙酰|组学|DAVID|KEGG|LFQ|SCRaV)/.test(await view.innerText()),
    );
    assert.equal(await view.locator("textarea").count(), 0);
    await run(m.key);
    console.log("FORM + PLOT PASSED", m.key);
  }
  report.checks.push(
    "Nine modules selected, files/sheets/header/columns mapped, matrices with 4 and 8 samples and 3 groups, checked and rendered through visible React forms; neutral result figures and data viewed",
    "All nine newly generated figures automatically displayed in the adjacent panel before any result-page click; image task IDs match the current run",
  );
  await page.screenshot({ path: path.join(root, "general-plotting.png") });
  await page.waitForTimeout(800);
  const generalDraft = (await read("custom/catalog", { scope: "general" }))
    .draft;
  assert.deepEqual(
    (await read("custom/catalog", { scope: "omics" })).draft,
    omicsBefore,
  );
  await page.getByRole("button", { name: "组学数据分析", exact: true }).click();
  await page.getByRole("tab", { name: "文件与专项绘图", exact: true }).click();
  const omics = page.locator(".omics-files-holder");
  await omics
    .getByRole("button", { name: "DAVID 自定义基因集", exact: true })
    .click();
  await page.waitForTimeout(650);
  await page
    .getByRole("button", { name: "自定义数据分析", exact: true })
    .click();
  assert.equal(
    await view.locator(".custom-form-area h2").innerText(),
    catalog.modules.find((m) => m.key === generalDraft.module).label,
  );
  await page.reload();
  await view.locator(".custom-form-area h2").waitFor();
  await page.waitForFunction(() =>
    [
      ...document.querySelectorAll(
        ".custom-page-holder .custom-inline-results img",
      ),
    ].some((img) => img.complete && img.naturalWidth > 0),
  );
  const restoredImage = await view
    .locator(".custom-inline-results img")
    .getAttribute("src");
  assert.equal(
    new URL(restoredImage, c.url).searchParams.get("task"),
    report.modules.generic_bar.task,
  );
  await view.getByRole("button", { name: "PCA 主成分图", exact: true }).click();
  await page.waitForFunction(
    (task) =>
      [
        ...document.querySelectorAll(
          ".custom-page-holder .custom-inline-results img",
        ),
      ].some(
        (img) =>
          new URL(img.src).searchParams.get("task") === task && img.complete,
      ),
    report.modules.generic_pca.task,
  );
  await view.getByRole("button", { name: "柱状图", exact: true }).click();
  assert.deepEqual(
    (await read("custom/catalog", { scope: "general" })).draft,
    generalDraft,
  );
  await page.getByRole("button", { name: "组学数据分析", exact: true }).click();
  await omics
    .locator(".custom-form-area h2")
    .filter({ hasText: "DAVID" })
    .waitFor();
  report.checks.push(
    "General, omics workflow and specialist drafts remain separate across navigation and refresh; old specialist configuration remains accessible",
  );
  await page.getByRole("button", { name: "批处理", exact: true }).click();
  batch = page.locator(".batch-page-holder");
  await history(report.modules.generic_pca.task);
  await batch.getByRole("button", { name: "复制配置", exact: true }).click();
  await batch
    .getByRole("checkbox", { name: "启用RSD 分布图", exact: true })
    .check();
  await batch.getByRole("tab", { name: /^批次数据/ }).click();
  await fill("批次比较名称", "Synthetic A", batch);
  await select("批次自定义模块", "generic_pca", batch);
  await select("复制导入到图形", "generic_rsd", batch);
  await batch
    .getByRole("button", { name: "复制本图导入到目标图形", exact: true })
    .click();
  await batch.getByRole("button", { name: "复制", exact: true }).click();
  await fill("批次比较名称", "Synthetic B", batch);
  await select("批次自定义模块", "generic_rsd", batch);
  await fill("图标题", "Group B RSD", batch);
  await page.waitForTimeout(650);
  let saved = (await read("batch/catalog", {})).config;
  assert.notEqual(
    JSON.parse(saved.items[0].graph_inputs || "{}").generic_rsd?.settings.title,
    JSON.parse(saved.items[1].graph_inputs).generic_rsd.settings.title,
  );
  await select("复制设置到组", "1 · Synthetic A", batch);
  await batch
    .getByRole("button", { name: "复制本图文件及参数", exact: true })
    .click();
  fs.writeFileSync(path.join(root, "fail-next-pca.flag"), "synthetic");
  const partial = await start("启动批处理");
  assert.equal(partial.status, "partial", JSON.stringify(partial));
  await history(partial.task_id);
  await batch
    .getByRole("button", { name: "继续未完成步骤", exact: true })
    .click();
  const resumed = await start("开始续跑");
  assert.equal(resumed.status, "complete", JSON.stringify(resumed));
  assert.equal(
    step(resumed, 0, "generic_rsd").run_dir,
    step(partial, 0, "generic_rsd").run_dir,
  );
  await history(resumed.task_id);
  await batch
    .getByRole("button", { name: "修改参数补图", exact: true })
    .click();
  await fill("图标题", "Replot PCA", batch);
  const replot = await start("执行补图");
  assert.equal(replot.status, "complete", JSON.stringify(replot));
  assert.equal(
    step(replot, 0, "generic_rsd").run_dir,
    step(resumed, 0, "generic_rsd").run_dir,
  );
  report.batch = { partial, resumed, replot };
  report.checks.push(
    "Independent batch uses the same general forms; explicit per-graph/per-group copy; injected one-step failure resumed; style replot preserves unchanged RSD",
  );
  await page
    .getByRole("button", { name: "自定义数据分析", exact: true })
    .click();
  await view.getByRole("button", { name: "PCA 主成分图", exact: true }).click();
  await check();
  fs.writeFileSync(path.join(root, "hold-pca.flag"), "cancel checkpoint");
  const pending = waitResponse("custom/run");
  await view.getByRole("button", { name: "开始绘图", exact: true }).click();
  const started = await (await pending).json();
  await view.getByRole("button", { name: "取消", exact: true }).click();
  const cancelled = await job(started.id);
  assert.equal(cancelled.status, "cancelled", JSON.stringify(cancelled));
  await page.waitForTimeout(500);
  assert.equal(
    await view.locator(".custom-inline-results img").count(),
    0,
    "Cancelled job must not display an earlier successful image",
  );
  fs.unlinkSync(path.join(root, "hold-pca.flag"));
  report.cancelled = cancelled;
  report.checks.push(
    "Active task cancelled through the shared cancellation event (test-only checkpoint delay)",
  );
  const before = JSON.parse(
    fs.readFileSync(path.join(root, "input-sha256-before.json"), "utf8"),
  );
  for (const [p, h] of Object.entries(before))
    assert.equal(
      crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex"),
      h,
    );
  assert.equal(legacy, 0);
  assert.deepEqual(errors, []);
  report.checks.push(
    "All input SHA256 hashes unchanged; no legacy request/window and no browser exception; no JSON editor",
  );
  await page.setViewportSize({ width: 1080, height: 800 });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth + 2,
    ),
    false,
  );
  await page.screenshot({ path: path.join(root, "inline-1080.png") });
  report.status = "passed";
  console.log("GENERAL REACT ACCEPTANCE PASSED");
}
main()
  .catch(async (e) => {
    report.status = "failed";
    report.error = e.stack;
    console.error(e);
    if (page)
      await page
        .screenshot({ path: path.join(root, "general-failure.png") })
        .catch(() => {});
    process.exitCode = 1;
  })
  .finally(async () => {
    fs.writeFileSync(
      path.join(root, "general-verification.json"),
      JSON.stringify(report, null, 2),
    );
    if (browser) await browser.close();
  });
