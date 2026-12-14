import { lookup } from "node:dns/promises";
import http from "node:http";
import https from "node:https";
import ipaddr from "ipaddr.js";
import { load } from "cheerio";
import Turndown from "turndown";

export function target(input) {
  const url = new URL(input);
  if (
    input.length > 2048 ||
    !["https:", "http:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.port ||
    !url.hostname.includes(".") ||
    /(^|\.)(localhost|internal|local|home|lan)\.?$/i.test(url.hostname)
  )
    throw Error("仅允许标准端口的公网 HTTP(S) 地址");
  return url;
}

export function checkIP(value) {
  const addr = ipaddr.parse(value);
  if (
    addr.kind() !== "ipv4" ||
    addr.range() !== "unicast" ||
    value === "168.63.129.16"
  )
    throw Error("禁止访问非公网地址");
}

export async function getPage(input, signal, follow = 4, browserHeaders = {}) {
  const url = target(input);
  const addresses = await lookup(url.hostname, { family: 4, all: true });
  for (const { address } of addresses) checkIP(address);
  // Pin the vetted DNS answer while preserving the original Host and TLS identity.
  const response = await new Promise((resolve, reject) => {
    const transport = url.protocol === "https:" ? https : http;
    transport
      .get(
        url,
        {
          signal,
          agent: false,
          family: 4,
          lookup: (_, opts, cb) => cb(null, addresses[0].address, 4),
          headers: {
            "user-agent": "AgentLab/1.3 (public document reader)",
            ...browserHeaders,
            "accept-encoding": "identity",
          },
        },
        resolve,
      )
      .on("error", reject);
  });
  const status = response.statusCode;
  if (status >= 300 && status < 400 && response.headers.location) {
    response.destroy();
    const location = target(new URL(response.headers.location, url).href).href;
    if (follow === null)
      return { status, headers: { location }, body: Buffer.alloc(0) };
    if (!follow) throw Error("跳转次数过多");
    return getPage(location, signal, follow - 1);
  }
  const mime = response.headers["content-type"] || "text/plain";
  if (
    status < 200 ||
    status >= 300 ||
    !/^(text\/|application\/(json|xml|rss\+xml|atom\+xml|javascript|xhtml\+xml))/i.test(
      mime,
    )
  ) {
    response.destroy();
    throw Error("网页不可读取，HTTP " + status);
  }
  const chunks = [];
  let size = 0;
  for await (const part of response) {
    size += part.length;
    if (size > 2_000_000) throw Error("网页超过 2 MB");
    chunks.push(part);
  }
  return {
    url: url.href,
    status,
    body: Buffer.concat(chunks),
    headers: { "content-type": mime },
  };
}

export function extract(page, reader) {
  const { url, status, body, headers } = page;
  const type = headers["content-type"];
  const text = new TextDecoder(
    type.match(/charset=["']?([\w-]+)/i)?.[1] || "utf-8",
  ).decode(body);
  if (!reader || !type.includes("html"))
    return { url, status, type, content: text.slice(0, 16000) };
  const $ = load(text);
  $(
    "script,style,iframe,svg,form,nav,footer,noscript,aside,object,[hidden]",
  ).remove();
  $("a,img").each((_, el) => {
    const attr = el.name === "a" ? "href" : "src";
    try {
      $(el).attr(attr, target(new URL($(el).attr(attr) || "", url).href).href);
    } catch {
      $(el).removeAttr(attr);
    }
  });
  const article = $('article,main,[role="main"]').first();
  const markdown = new Turndown({
    headingStyle: "atx",
    codeBlockStyle: "fenced",
  }).turndown((article.length ? article : $("body")).html() || "");
  return {
    url,
    title: $("title").text().slice(0, 200),
    markdown: markdown.slice(0, 16000),
  };
}
