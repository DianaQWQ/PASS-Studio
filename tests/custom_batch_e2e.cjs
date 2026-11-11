/* Synthetic UI checks for shared batch inputs, controlled failure, strict resume,
 * replot, cancellation and input immutability. No config serialization is edited. */
const { chromium } = require(
  process.env.PROMS_PLAYWRIGHT_MODULE || "playwright",
);
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");
const assert = require("node:assert/strict");
const c = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const root = c.output;
const modules = JSON.parse(
  fs.readFileSync(path.join(root, "react-verification.json"), "utf8"),
);
const report = {
  checks: [],
  scope: "synthetic local React batch; no online services",
};
let browser, page, batch;
const hash = (p) =>
  crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex");
const tree = (folder) =>
  Object.fromEntries(
    fs
      .readdirSync(folder, { recursive: true, withFileTypes: true })
      .filter((d) => d.isFile())
      .map((d) => {
        const p = path.join(d.parentPath || d.path, d.name);
        return [p, hash(p)];
      }),
  );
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
      const v = await r.json();
      if (!r.ok) throw Error(v.error);
      return v;
    },
    { name, body },
  );
async function waitJob(id) {
  const until = Date.now() + 180000;
  while (Date.now() < until) {
    const { job } = await read("progress");
    if (job?.id === id && job.status !== "running" && job.task_id) return job;
    await page.waitForTimeout(150);
  }
  throw Error("Batch timed out");
}
async function start(label) {
  const pending = page.waitForResponse((r) =>
    r.url().endsWith("/api/batch/run"),
  );
  await batch.getByRole("button", { name: label, exact: true }).click();
  const response = await pending;
  const started = await response.json();
  if (!response.ok()) throw Error(started.error);
  return waitJob(started.id);
}
async function history(task) {
  await batch.getByRole("tab", { name: "运行与结果", exact: true }).click();
  await batch
    .getByRole("button", { name: "刷新批次历史", exact: true })
    .click();
  const rows = await read("batch/history", {});
  const h = rows.find((h) => h.task === task);
  assert(h);
  await batch.getByLabel("批次历史", { exact: true }).selectOption(h.id);
  return h;
}
const step = (job, row, key) =>
  job.batch.rows[row].steps.find((s) => s.stage === key && s.run_dir);
async function main() {
  browser = await chromium.launch({ channel: "msedge", headless: true });
  page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  page.setDefaultTimeout(25000);
  const errors = [];
  let legacy = 0;
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("request", (r) => {
    if (r.url().endsWith("/api/legacy")) legacy++;
  });
  await page.goto(c.url);
  await page.getByRole("button", { name: "批处理", exact: true }).click();
  batch = page.locator(".batch-page-holder");
  await history(modules.modules.protein_pca.task);
  await batch.getByRole("button", { name: "复制配置", exact: true }).click();
  const catalog = await read("batch/catalog", {});
  const rsd = catalog.modules.find((m) => m.key === "protein_rsd");
  await batch
    .getByRole("checkbox", { name: "启用" + rsd.label, exact: true })
    .check();
  await batch.getByRole("tab", { name: /^批次数据/ }).click();
  await batch.getByLabel("批次比较名称", { exact: true }).fill("合成组一");
  await batch
    .getByLabel("批次自定义模块", { exact: true })
    .selectOption("protein_pca");
  await batch
    .getByLabel("复制导入到图形", { exact: true })
    .selectOption("protein_rsd");
  await batch
    .getByRole("button", { name: "复制本图导入到目标图形", exact: true })
    .click();
  await batch.getByRole("button", { name: "复制", exact: true }).click();
  await batch.getByLabel("批次比较名称", { exact: true }).fill("合成组二");
  await batch
    .getByLabel("批次自定义模块", { exact: true })
    .selectOption("protein_rsd");
  await batch
    .getByLabel("图标题", { exact: true })
    .fill("Synthetic second-group RSD");
  await batch
    .getByRole("button", { name: "检查本组本图", exact: true })
    .click();
  await batch.locator(".custom-check").waitFor();
  await page.waitForTimeout(650);
  let saved = (await read("batch/catalog", {})).config;
  const first = JSON.parse(saved.items[0].graph_inputs);
  const second = JSON.parse(saved.items[1].graph_inputs);
  assert.notEqual(
    first.protein_rsd.settings.title,
    second.protein_rsd.settings.title,
  );
  report.checks.push(
    "Per-group, per-graph settings isolate changes; shared matrix column/sample form previews real input",
  );
  await batch
    .getByLabel("复制设置到组", { exact: true })
    .selectOption("1 · 合成组一");
  await batch
    .getByRole("button", { name: "复制本图文件及参数", exact: true })
    .click();
  await page.waitForTimeout(650);
  saved = (await read("batch/catalog", {})).config;
  assert.equal(
    JSON.parse(saved.items[0].graph_inputs).protein_rsd.settings.title,
    JSON.parse(saved.items[1].graph_inputs).protein_rsd.settings.title,
  );
  assert.equal(await batch.locator('textarea[aria-label*="JSON"]').count(), 0);
  report.checks.push(
    "Explicit copy across charts and groups; original CSV/preset formats retained without JSON editors",
  );
  fs.writeFileSync(
    path.join(root, "fail-next-pca.flag"),
    "synthetic controlled failure",
  );
  const partial = await start("启动批处理");
  assert.equal(partial.status, "partial", JSON.stringify(partial));
  assert(step(partial, 0, "protein_rsd"));
  assert(step(partial, 1, "protein_pca"));
  const preserved = tree(partial.batch.run_dir);
  report.partial = partial;
  report.checks.push(
    "Two-group batch runs original Python runners; one controlled failure does not discard independent successes",
  );
  await history(partial.task_id);
  await batch
    .getByRole("button", { name: "继续未完成步骤", exact: true })
    .click();
  const resumed = await start("开始续跑");
  assert.equal(resumed.status, "complete", JSON.stringify(resumed));
  assert.equal(
    step(resumed, 0, "protein_rsd").run_dir,
    step(partial, 0, "protein_rsd").run_dir,
  );
  assert.equal(
    step(resumed, 1, "protein_pca").run_dir,
    step(partial, 1, "protein_pca").run_dir,
  );
  assert.deepEqual(tree(partial.batch.run_dir), preserved);
  report.resumed = resumed;
  report.checks.push(
    "Strict UI resume completes only failed steps, reuses successful graphs, preserves the original checkpoint bytes",
  );
  await history(resumed.task_id);
  await batch
    .getByRole("button", { name: "修改参数补图", exact: true })
    .click();
  await batch.getByLabel("字体大小（pt）", { exact: true }).fill("14");
  const replotted = await start("执行补图");
  assert.equal(replotted.status, "complete", JSON.stringify(replotted));
  assert.notEqual(
    step(replotted, 0, "protein_pca").run_dir,
    step(resumed, 0, "protein_pca").run_dir,
  );
  assert.equal(
    step(replotted, 0, "protein_rsd").run_dir,
    step(resumed, 0, "protein_rsd").run_dir,
  );
  report.replotted = replotted;
  report.checks.push(
    "UI replot regenerates the changed PCA style and reuses unchanged RSD outputs",
  );
  await page.screenshot({ path: path.join(root, "batch-resume-replot.png") });
  await page.getByRole("button", { name: "组学数据分析", exact: true }).click();
  await page.getByRole("tab", { name: "文件与专项绘图", exact: true }).click();
  const custom = page.locator(".omics-files-holder");
  const cc = await read("custom/catalog", {});
  const heat = cc.modules.find((m) => m.key === "protein_heatmap_six");
  await custom.getByRole("button", { name: heat.label, exact: true }).click();
  for (const [key, v] of [
    ["width_in", "10"],
    ["height_in", "8"],
    ["dpi", "600"],
  ])
    await custom
      .getByLabel(heat.parameters.find((p) => p.key === key).label, {
        exact: true,
      })
      .fill(v);
  let pending = page.waitForResponse((r) =>
    r.url().endsWith("/api/custom/check"),
  );
  await custom.getByRole("button", { name: "检查与预览", exact: true }).click();
  assert((await (await pending).json()).valid);
  pending = page.waitForResponse((r) => r.url().endsWith("/api/custom/run"));
  await custom.getByRole("button", { name: "开始分析", exact: true }).click();
  const started = await (await pending).json();
  assert(started.id);
  await custom.getByRole("button", { name: "取消", exact: true }).click();
  const canceled = await waitJob(started.id);
  assert.equal(canceled.status, "cancelled", JSON.stringify(canceled));
  report.cancelled = canceled;
  report.checks.push(
    "React cancel interrupts an active custom R heatmap task through the shared cancellation event",
  );
  assert.equal(legacy, 0);
  assert.deepEqual(errors, []);
  const before = JSON.parse(
    fs.readFileSync(path.join(root, "input-sha256-before.json"), "utf8"),
  );
  assert.deepEqual(tree(path.join(root, "inputs")), before);
  report.checks.push(
    "All original synthetic input hashes unchanged; no legacy request; no browser errors",
  );
  report.status = "passed";
  fs.writeFileSync(path.join(root, "finish.flag"), "finish");
  console.log("BATCH/RESUME/REPLOT/CANCEL PASSED");
}
main()
  .catch(async (e) => {
    report.status = "failed";
    report.error = e.stack;
    if (page)
      await page
        .screenshot({ path: path.join(root, "batch-failure.png") })
        .catch(() => {});
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    fs.writeFileSync(
      path.join(root, "batch-verification.json"),
      JSON.stringify(report, null, 2),
    );
    if (browser) await browser.close();
  });
