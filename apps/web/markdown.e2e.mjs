import { chromium } from "playwright";
import assert from "node:assert/strict";

const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
});
try {
  const page = await browser.newPage();
  page.setDefaultTimeout(12000);
  const sample = [
    "## 统计结果",
    "",
    "**合计** 350",
    "",
    "- 华东",
    "- 华南",
    "",
    "| 地区 | 销售额 |",
    "| --- | ---: |",
    "| 华东 | 200 |",
    "",
    "> 说明",
    "",
    "```python",
    "print(350)",
    "```",
    "",
    "[链接](https://example.org) [无效](javascript:alert%281%29)",
    "<img src=x onerror=alert(1)>",
  ].join("\n");
  const fixtures = {
    catalog: { agents: [{ id: "general", name: "通用助手" }], workflows: [] },
    sessions: [{ session_id: "s", title: "格式测试", agent_id: "general" }],
    files: [],
    "sessions/s/turns": [
      { turn_id: "old", message: "**原文**", output: { text: sample } },
      { turn_id: "live", message: "继续", status: "running" },
    ],
    "sessions/s/tasks": [
      {
        task_id: "t",
        turn_id: "live",
        goal: "继续",
        status: "running",
        progress: 0,
        artifacts: [],
      },
    ],
  };
  await page.route("**/api/v1/**", (route) => {
    const path = route.request().url().split("/api/v1/")[1];
    if (path === "tasks/t/events")
      return route.fulfill({
        contentType: "text/event-stream",
        body: ["## 统计结果\n", "\n**完成**"]
          .map(
            (text) =>
              "data: " +
              JSON.stringify({ turn_id: "live", type: "message.delta", text }) +
              "\n\n",
          )
          .join(""),
      });
    return route.fulfill({ json: fixtures[path] });
  });
  await page.addInitScript(() => sessionStorage.setItem("key", "fixture"));
  await page.goto(process.env.LAB_WEB_TEST_URL || "http://127.0.0.1:5173");
  await page.getByText("格式测试", { exact: true }).click();
  await page.locator(".markdown strong").filter({ hasText: "完成" }).waitFor();
  assert.equal(await page.locator(".markdown h2").count(), 2);
  assert.equal(await page.locator(".markdown li").count(), 2);
  assert.equal(await page.locator(".markdown td").last().innerText(), "200");
  assert.equal(
    await page.locator(".markdown pre code").textContent(),
    "print(350)\n",
  );
  assert.equal(await page.locator(".markdown blockquote").count(), 1);
  assert.equal(await page.locator(".markdown a").count(), 1);
  assert.equal(await page.locator(".markdown img, .bubble strong").count(), 0);
  await page.getByTitle("切换主题").click();
  await page.locator(".dark .markdown table").waitFor();
  console.log(
    "PASS: history, SSE, headings, lists, tables, quotes, code, links, dark mode",
  );
} finally {
  await browser.close();
}
