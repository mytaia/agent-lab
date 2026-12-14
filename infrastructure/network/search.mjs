import { load } from "cheerio";
import { getPage, target } from "./public.mjs";

export function endpoints(query, category) {
  const q = encodeURIComponent(query);
  const chinese = /[\u3400-\u9fff]/.test(query);
  if (category === "news")
    return [
      "https://www.baidu.com/s?tn=news&word=" + q,
      "https://news.google.com/rss/search?q=" +
        q +
        (chinese
          ? "&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
          : "&hl=en-US&gl=US&ceid=US:en"),
    ];
  if (category === "images")
    return [
      "https://image.baidu.com/search/index?tn=baiduimage&word=" + q,
      "https://www.google.com/search?udm=2&q=" + q,
    ];
  return [
    "https://www.baidu.com/s?wd=" + q,
    "https://www.google.com/search?q=" + q,
  ];
}

function link(base, value) {
  if (!value) return "";
  try {
    const u = new URL(value, base);
    if (u.hostname === "www.google.com" && u.pathname === "/url")
      return target(u.searchParams.get("q") || u.searchParams.get("url")).href;
    return target(u.href).href;
  } catch {
    return "";
  }
}

export function parse(html, base, category, source) {
  const rss = base.includes("news.google.com/rss/");
  const $ = load(html, { xmlMode: rss });
  const items = [];
  if (
    !rss &&
    /安全验证|unusual traffic|are you a robot/i.test($("title").text())
  )
    return [];
  function add(url, title, summary = "", image = "", published = "") {
    if (!url || !title || items.some((x) => x.url === url)) return;
    items.push({
      source,
      url,
      title: title.trim().slice(0, 180),
      summary: summary.trim().slice(0, 380),
      ...(image ? { image_url: image } : {}),
      ...(published ? { published } : {}),
    });
  }
  if (rss) {
    $("item").each((_, el) =>
      add(
        link(base, $(el).find("link").text()),
        $(el).find("title").text(),
        $(el).find("source").text(),
        "",
        $(el).find("pubDate").text(),
      ),
    );
  } else if (category === "images") {
    $("a[href], [data-objurl], [data-imgurl]").each((_, el) => {
      const a = $(el),
        img = a.find("img").first();
      const href = link(base, a.attr("href"));
      const params = href ? new URL(href).searchParams : new URLSearchParams();
      const image = link(
        base,
        params.get("imgurl") ||
          a.attr("data-objurl") ||
          a.attr("data-imgurl") ||
          img.attr("data-src") ||
          img.attr("src"),
      );
      const url =
        link(base, params.get("imgrefurl") || a.attr("data-fromurl")) || href;
      if (
        !img.attr("alt") &&
        !a.attr("title") &&
        !params.has("imgurl") &&
        !a.attr("data-objurl") &&
        !a.attr("data-imgurl")
      )
        return;
      if (image && url && !url.startsWith("https://www.google.com/search"))
        add(url, img.attr("alt") || a.attr("title") || "图片", "", image);
    });
  } else {
    $("h3").each((_, el) => {
      const heading = $(el);
      const href =
        heading.find("a").attr("href") || heading.closest("a").attr("href");
      const block = heading.closest(
        ".result,.c-container,.g,[data-snhf],.MjjYud",
      );
      add(
        link(base, href),
        heading.text(),
        block
          .find('.c-abstract,.VwiC3b,.c-span-last,[class*="summary"]')
          .first()
          .text(),
      );
    });
  }
  return items;
}

export async function search({ query, category, limit }, signal, browse) {
  const urls = endpoints(query, category);
  const responses = await Promise.all(
    urls.map(async (url, i) => {
      const source = i ? "Google" : "百度";
      try {
        let html;
        if (url.includes("/rss/")) {
          html = (await getPage(url, signal)).body.toString();
        } else {
          html = await browse({ url }, signal, true);
        }
        const results = parse(html, url, category, source);
        return {
          source,
          results,
          status: results.length ? "成功" : "无可解析结果或需要验证",
        };
      } catch {
        return { source, results: [], status: "连接受限、验证或超时" };
      }
    }),
  );
  const results = [];
  for (let i = 0; i < limit; i++)
    for (const response of responses) {
      const row = response.results[i];
      if (
        row &&
        results.length < limit &&
        !results.some((r) => r.url === row.url)
      )
        results.push(row);
    }
  return {
    results,
    engines: responses.map(({ source, status }) => ({ source, status })),
    ...(!results.length
      ? {
          error: "未获取到可验证结果，请勿编造。可手动打开搜索页面。",
          links: urls,
        }
      : {}),
  };
}
