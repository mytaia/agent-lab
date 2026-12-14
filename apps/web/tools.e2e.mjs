import { chromium } from "playwright";
import assert from "node:assert/strict";
import fs from "node:fs";
import { parseEnv } from "node:util";
const key = process.env.LAB_WEB_TEST_KEY || parseEnv(fs.readFileSync("../../.env", "utf8")).LAB_API_KEYS.split(
  ",",
)[0];
const browser = await chromium.launch({
  channel: process.env.BROWSER_CHANNEL || "chrome",
});
try {
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  page.setDefaultTimeout(10000);
  let saved;
  await page.route("**/api/v1/config/agents", (route) => {
    saved = route.request().postDataJSON();
    return route.fulfill({ json: saved });
  });
  await page.goto(process.env.LAB_WEB_TEST_URL || "http://127.0.0.1:5173");
  await page.getByLabel("访问密钥").fill(key);
  await page.getByText("进入工作台").click();
  await page.getByRole("button",{name:"智能体",exact:true}).click();
  await page
    .locator(".cards > .ant-card")
    .filter({ hasText: "通用助手" })
    .first()
    .getByRole("button",{name:"配置工具与发布"})
    .click();
  await page.getByRole("tab",{name:"工具与权限"}).click();
  await page.getByText("可用工具 · 已选 7").waitFor();
  await page.getByText("创建计划项",{exact:true}).click();
  await page.getByText("网络工具",{exact:true}).click();
  const network = page.getByText("全部网络工具",{exact:true})
  await network.click()
  await page.getByText("可用工具 · 已选 14").waitFor()
  await network.click()
  for(const name of ["网页搜索","新闻搜索","图片搜索","网页阅读","网页抓取","浏览器自动化"])
    await page.getByText(name,{exact:true}).click();
  await page.getByText("平台扩展",{exact:true}).click();
  await page.getByLabel("默认时区").selectOption("UTC");
  await page.getByLabel("搜索工具").fill("检索");
  await page.getByText("表格检索", { exact: true }).click();
  await page.getByLabel("单次最多读取行数").selectOption("5");
  await page.getByLabel("搜索工具").fill("");
  for (const name of ["读取文件", "写入文件", "执行 Shell", "执行 Python"]) {
    await page.getByText(name, { exact: true }).click();
  }
  await page.getByLabel("沙箱超时").selectOption("15");
  await page.getByRole("button", { name: "发布版本", exact: true }).click();
  await page.getByText(/已发布，新会话/).waitFor();
  for(const tool of ["WebSearch","NewsSearch","ImageSearch","WebReader","WebFetch","Browser"])
    assert(saved.tools.includes(tool));
  assert(saved.source_agent==="general" && saved.tools.includes("TaskCreate"));
  assert(saved.tools.includes("sheet_rows") && !saved.tools.includes("report"));
  assert.equal(saved.tool_options.timezone, "UTC");
  assert.equal(saved.tool_options.row_limit, 5);
  assert.equal(saved.tool_options.timeout, 15);
  for (const tool of ["run_shell", "run_python", "read_file", "write_file"])
    assert(saved.tools.includes(tool));
  console.log(
    "PASS: select tools, search, timezone, row limit, publish payload",
  );
} finally {
  await browser.close();
}
