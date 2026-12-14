import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs";
import { parseEnv } from "node:util";
const key = process.env.LAB_WEB_TEST_KEY || parseEnv(fs.readFileSync("../../.env", "utf8")).LAB_API_KEYS.split(
  ",",
)[0];
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
  headless: true,
});
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
page.setDefaultTimeout(20000);
const button = (name) => page.getByRole("button", { name, exact: true });
const errors = [];
page.on("pageerror", (err) => errors.push(err.message));
try {
  await page.goto(process.env.LAB_WEB_TEST_URL || "http://127.0.0.1:5173");
  await page.getByLabel("访问密钥").fill(key);
  await button("进入工作台").click();
  await button("新建会话").waitFor();
  await page
    .locator("input[type=file]")
    .setInputFiles({
      name: "销售示例.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(
        "地区,收入,利润\n华东,120,30\n华南,60,10\n华东,80,12",
      ),
    });
  await page.getByText("销售示例.csv ×").waitFor();
  const title = "销售示例 " + Date.now();
  await page.locator("textarea").fill(title);
  await button("发送").click();
  await button("确认生成").waitFor();
  await page.reload();
  await button(title).click();
  await page.getByLabel("求和列").selectOption({ label: "收入" });
  await button("确认生成").click();
  await page.locator('.reply').getByText(/收入合计 260/).waitFor();
  const dl = page.waitForEvent("download");
  await button("分组汇总.xlsx").first().click();
  const f = await dl;
  assert.equal(f.suggestedFilename(), "分组汇总.xlsx");
  assert(fs.statSync(await f.path()).size > 1000);
  await page.screenshot({ path: "../../output/playwright/workbench.png" });
  await button("流程设计").click();
  await page.locator(".react-flow__node").first().waitFor();
  assert.equal(await page.locator(".react-flow__node").count(), 5);
  await page.getByLabel("流程名").fill("销售分析示范");
  await button("发布流程").click();
  await page.getByText(/已发布 v/).waitFor();
  await button("智能体").click();
  await page.getByText("新建智能体").waitFor();
  assert.deepEqual(errors, []);
  console.log(
    "PASS: upload, resume, confirm, report, download, workflow, registry",
  );
} catch (e) {
  console.log((await page.locator("body").innerText()).slice(-450), errors);
  throw e;
} finally {
  await browser.close();
}
