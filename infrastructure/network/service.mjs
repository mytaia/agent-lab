import http from "node:http";
import { search } from "./search.mjs";
import { chromium } from "playwright-core";
import { target, getPage, extract } from "./public.mjs";

async function browse({ url, selector, click }, signal, forSearch = false) {
  target(url);
  const browser = await chromium.launch({
    executablePath: "/usr/bin/chromium-headless-shell",
    timeout: 8000,
    args: [
      "--disable-dev-shm-usage",
      "--disable-background-networking",
      "--proxy-server=http://127.0.0.1:1",
      "--proxy-bypass-list=<-loopback>",
      "--disable-quic",
      "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    ],
  });
  const close = () => browser.close().catch(() => {});
  signal.addEventListener("abort", close, { once: true });
  try {
    signal.throwIfAborted();
    const ctx = await browser.newContext({
      serviceWorkers: "block",
      acceptDownloads: false,
    });
    let remaining = 36,
      bytes = 0;
    await ctx.routeWebSocket("**/*", (ws) => ws.close());
    await ctx.route("**/*", async (route) => {
      try {
        const req = route.request();
        if (
          req.method() !== "GET" ||
          !["document", "script", "stylesheet", "xhr", "fetch"].includes(
            req.resourceType(),
          ) ||
          --remaining < 0
        )
          throw Error();
        const headers = await req.allHeaders();
        const result = await getPage(req.url(), signal, null, {
          "user-agent": headers["user-agent"],
          accept: headers.accept || "*/*",
          ...(headers.cookie ? { cookie: headers.cookie } : {}),
        });
        // Browser redirects must also go through the address check. Chromium
        // otherwise follows the first redirect outside the route handler.
        if (result.headers.location) {
          const next = target(result.headers.location);
          if (
            req.resourceType() !== "document" ||
            /captcha|\/sorry\/|wappass|bioc-static/.test(
              next.hostname + next.pathname,
            )
          )
            throw Error();
          const escaped = next.href
            .replaceAll("&", "&amp;")
            .replaceAll('"', "&quot;");
          await route.fulfill({
            status: 200,
            contentType: "text/html",
            body: '<meta http-equiv="refresh" content="0;url=' + escaped + '">',
          });
          return;
        }
        bytes += result.body.length;
        if (bytes > 6_000_000) throw Error();
        await route.fulfill({
          status: result.status,
          headers: result.headers,
          body: result.body,
        });
      } catch {
        await route.abort().catch(() => {});
      }
    });
    const page = await ctx.newPage();
    page.setDefaultTimeout(4000);
    await page.goto(url, { waitUntil: "domcontentloaded", timeout: 12000 });
    if (forSearch) {
      await page
        .waitForFunction(
          () => document.querySelector("h3, [data-objurl], a img") !== null,
          null,
          { timeout: 3500 },
        )
        .catch(() => {});
      if (/captcha|\/sorry\/|verify|wappass/.test(page.url())) throw Error();
      await page
        .waitForLoadState("networkidle", { timeout: 2300 })
        .catch(() => {});
      return (await page.content()).slice(0, 3500000);
    }
    if (click)
      await page
        .locator("css=" + click)
        .first()
        .click();
    await page
      .waitForLoadState("networkidle", { timeout: 1500 })
      .catch(() => {});
    const part = page.locator("css=" + (selector || "body")).first();
    await part.waitFor({ state: "visible" });
    await page
      .waitForLoadState("networkidle", { timeout: 1800 })
      .catch(() => {});
    const text = await part.evaluate((el) => el.innerText.slice(0, 12000));
    const links = await page.locator("a[href]").evaluateAll((as) =>
      as
        .filter((a) => /^https?:/.test(a.href))
        .slice(0, 15)
        .map((a) => [a.innerText.slice(0, 100), a.href.slice(0, 512)]),
    );
    return {
      url: target(page.url()).href,
      title: (await page.title()).slice(0, 200),
      text,
      links,
    };
  } finally {
    await close();
  }
}

let active = 0;
http
  .createServer(async (req, res) => {
    res.setHeader("Content-Type", "application/json");
    if (req.url === "/health") return res.end('{"ok":true}');
    if (
      req.method !== "POST" ||
      req.url !== "/read" ||
      req.headers["content-type"] !== "application/json" ||
      active >= 3
    ) {
      res.writeHead(400);
      return res.end("{}");
    }
    active++;
    try {
      let raw = "";
      for await (const part of req) {
        raw += part;
        if (raw.length > 8192) throw Error();
      }
      const data = JSON.parse(raw);
      if (
        data.tool === "Search" &&
        (typeof data.query !== "string" ||
          data.query.length > 300 ||
          !Number.isInteger(data.limit) ||
          data.limit < 1 ||
          data.limit > 10)
      )
        throw Error();
      const signal = AbortSignal.timeout(
        data.tool === "WebReader" || data.tool === "WebFetch" ? 11000 : 20000,
      );
      const result =
        data.tool === "Search"
          ? await search(data, signal, browse)
          : data.tool === "Browser"
            ? await browse(data, signal)
            : extract(
                await getPage(data.url, signal),
                data.tool === "WebReader",
              );
      res.end(JSON.stringify(result));
    } catch {
      res.end(
        JSON.stringify({
          error: "读取失败。请检查公网地址、网页类型、访问限制或 CSS 选择器。",
        }),
      );
    } finally {
      active--;
    }
  })
  .listen(8090);
