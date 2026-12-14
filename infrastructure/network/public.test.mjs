import test from "node:test";
import assert from "node:assert/strict";
import { target, checkIP, extract, getPage } from "./public.mjs";

test("reject local, private, metadata, userinfo and non-HTTP destinations", async () => {
  for (const value of [
    "127.0.0.1",
    "10.1.2.3",
    "172.16.0.1",
    "192.168.0.1",
    "169.254.169.254",
    "168.63.129.16",
    "100.100.100.200",
    "::ffff:127.0.0.1",
    "::1",
  ])
    assert.throws(() => checkIP(value));
  for (const url of [
    "https://localhost",
    "http://redis",
    "file:///tmp/x",
    "http://[::1]/",
    "https://user@site.example/",
    "http://example.org:8080",
  ])
    assert.throws(() => target(url));
  await assert.rejects(
    getPage("http://2130706433/", AbortSignal.timeout(1000)),
    /非公网/,
  );
  checkIP("1.1.1.1");
});
test("text vs Markdown, remove active content and resolve relative links", () => {
  const page = {
    url: "https://example.org/",
    status: 200,
    body: Buffer.from(
      '<title>示例</title><nav>menu</nav><main><h1>标题</h1><a href="/docs">文档</a><script>unused()</script></main>',
    ),
    headers: { "content-type": "text/html" },
  };
  assert.match(extract(page, false).content, /<main>/);
  const md = extract(page, true);
  assert.equal(md.title, "示例");
  assert.match(md.markdown, /# 标题/);
  assert.match(md.markdown, /https:\/\/example.org\/docs/);
  assert.doesNotMatch(md.markdown, /unused|menu/);
});

import { parse, search, endpoints } from "./search.mjs";
test("Baidu and Google public results, deduplication and fallback", async () => {
  const b = '<h3><a href="https://example.org/report">report</a></h3>';
  const g =
    '<a href="/url?q=https%3A%2F%2Fexample.org%2Freport"><h3>Report</h3></a>';
  const input = { query: "alpha&beta", category: "general", limit: 4 };
  assert.match(endpoints(input.query, input.category)[0], /alpha%26beta/);
  const result = await search(input, null, async ({ url }) =>
    url.includes("baidu") ? b : g,
  );
  assert.equal(result.results.length, 1);
  const fallback = await search(input, null, async ({ url }) => {
    if (url.includes("baidu")) throw Error();
    return g;
  });
  assert.equal(fallback.results[0].source, "Google");
  assert.equal(fallback.results[0].url, "https://example.org/report");
  const failed = await search(input, null, async () => "");
  assert.ok(failed.error && failed.links.length === 2);
});
test("news dates and source pages for image results", () => {
  const xml =
    "<rss><item><title>News</title><link>https://example.org/news</link><pubDate>Today</pubDate></item></rss>";
  assert.equal(
    parse(xml, endpoints("test", "news")[1], "news", "Google")[0].published,
    "Today",
  );
  const images =
    '<a href="/imgres?imgurl=https://example.org/i.jpg&amp;imgrefurl=https://example.org/p"><img alt="a"></a>';
  const [hit] = parse(
    images,
    endpoints("test", "images")[1],
    "images",
    "Google",
  );
  assert.equal(hit.image_url, "https://example.org/i.jpg");
  assert.equal(hit.url, "https://example.org/p");
});
