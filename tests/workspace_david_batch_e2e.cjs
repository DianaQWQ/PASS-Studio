/* Synthetic DAVID batch form check. The acceptance server injects the explicit
 * offline DAVID interface fixture; this never verifies the real online service. */
const { chromium } = require(
  process.env.PROMS_PLAYWRIGHT_MODULE || "playwright",
);
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const c = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
let browser, page;
const report = {
  scope: "synthetic React DAVID batch; OFFLINE injected interface fixture only",
};
async function read(name, body) {
  return page.evaluate(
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
}
async function main() {
  browser = await chromium.launch({ channel: "msedge", headless: true });
  page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  page.setDefaultTimeout(25000);
  await page.goto(c.url);
  await page.getByRole("button", { name: "批处理", exact: true }).click();
  const batch = page.locator(".batch-page-holder");
  await batch.getByRole("tab", { name: "运行与结果", exact: true }).click();
  const task = JSON.parse(
    fs.readFileSync(path.join(c.output, "workspace-specialist-verification.json"), "utf8"),
  ).modules.david_enrichment.task;
  const h = (await read("batch/history", {})).find((h) => h.task === task);
  assert(h);
  await batch.getByLabel("批次历史", { exact: true }).selectOption(h.id);
  await batch.getByRole("button", { name: "复制配置", exact: true }).click();
  const catalog = await read("batch/catalog", {});
  const go = catalog.modules.find((m) => m.key === "go_bubble");
  assert(go);
  await batch.getByRole("tab", { name: "流程与参数", exact: true }).click();
  await batch.getByRole("checkbox", { name: "启用" + go.label, exact: true }).check();
  await batch
    .getByLabel("批处理 DAVID 邮箱", { exact: true })
    .fill("fixture@example.invalid");
  await batch.getByRole("tab", { name: /^批次数据/ }).click();
  await batch.getByLabel("批次自定义模块", { exact: true }).selectOption("david_enrichment");
  await batch
    .getByLabel("批次比较名称", { exact: true })
    .fill("离线合成DAVID批次");
  await batch.getByLabel("集合名称", { exact: true }).fill("离线合成批次前景");
  const pending = page.waitForResponse((r) =>
    r.url().endsWith("/api/custom/check"),
  );
  await batch
    .getByRole("button", { name: "检查本组本图", exact: true })
    .click();
  const preview = await (await pending).json();
  assert.equal(preview.valid, true);
  assert.deepEqual(preview.david.foreground.identifiers, [
    "7157",
    "1956",
    "5290",
  ]);
  await batch.getByLabel("实际提交前景列表", { exact: true }).waitFor();
  const starting = page.waitForResponse((r) =>
    r.url().endsWith("/api/batch/run"),
  );
  await batch.getByRole("button", { name: "启动批处理", exact: true }).click();
  const response = await starting;
  const started = await response.json();
  assert(response.ok(), JSON.stringify(started));
  let job;
  const until = Date.now() + 90000;
  while (Date.now() < until) {
    job = (await read("progress")).job;
    if (job?.id === started.id && job.status !== "running" && job.task_id)
      break;
    await page.waitForTimeout(150);
  }
  assert.equal(job.status, "complete", JSON.stringify(job));
  const steps = job.batch.rows.flatMap((r) => r.steps);
  for (const stage of ["david_enrichment", "go_bubble"])
    assert(steps.some((s) => s.stage === stage && s.status === "complete"), JSON.stringify(steps));
  await batch.getByRole("button", { name: "结果图集", exact: true }).click();
  await page.getByRole("table", { name: "结果数据", exact: true }).waitFor();
  report.status = "passed";
  report.task = job.task_id;
  report.checks = [
    "Same DAVID file/paste forms work in the independent batch page",
    "Per-row set name, foreground/background list preview and selection fingerprint are used",
    "Existing DAVID pipeline completed with OFFLINE fixture and registered result tables",
    "The same batch hands its DAVID result to the original R GO plot runner and completes both stages",
  ];
  await page.screenshot({
    path: path.join(c.output, "david-batch-offline.png"),
  });
  console.log("DAVID BATCH FORM OFFLINE FIXTURE PASSED");
}
main()
  .catch((e) => {
    report.status = "failed";
    report.error = e.stack;
    console.error(e);
    process.exitCode = 1;
  })
  .finally(async () => {
    fs.writeFileSync(
      path.join(c.output, "david-batch-verification.json"),
      JSON.stringify(report, null, 2),
    );
    if (browser) await browser.close();
  });
