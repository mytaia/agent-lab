"""Opt-in network tools. Only operator-defined services receive requests from the worker."""

import json
from urllib.parse import urlsplit

import httpx

NETWORK = {
    "WebSearch": ("网页搜索", "搜索公开网页，返回标题、摘要和来源链接。", "搜索"),
    "NewsSearch": ("新闻搜索", "检索新闻报道，返回来源和可用的发布时间。", "搜索"),
    "ImageSearch": ("图片搜索", "检索图片及原始页面，返回链接，不自动下载。", "搜索"),
    "WebFetch": ("网页抓取", "读取公开网页的原始 HTML、JSON 或文本。", "网页访问"),
    "WebReader": ("网页阅读", "提取正文并转换为 Markdown，保留来源链接。", "网页访问"),
    "Browser": (
        "浏览器自动化",
        "在独立 Chromium 中渲染页面，支持 CSS 定位、点击和内容提取。仅允许 GET。",
        "网页访问",
    ),
}


def link(url):
    try:
        p = urlsplit(url)
        if (
            p.scheme in {"http", "https"}
            and p.hostname
            and not p.username
            and not p.password
            and len(url) <= 2048
        ):
            return url
    except (TypeError, ValueError):
        pass
    return ""


def search(query, category, limit):
    if not query.strip() or len(query) > 300:
        return "请输入 1 至 300 个字符的查询。"
    return request(
        dict(
            tool="Search", query=query, category=category, limit=min(10, max(1, limit))
        )
    )


def read(tool, url, selector="", click=""):
    if not link(url) or len(selector) + len(click) > 500:
        return "请提供公开网页链接与有效的 CSS 选择器。"
    return request(dict(tool=tool, url=url, selector=selector, click=click))


def request(payload):
    try:
        result = httpx.post(
            "http://browser:8090/read",
            json=payload,
            timeout=23,
            trust_env=False,
        )
        result.raise_for_status()
        return json.dumps(result.json(), ensure_ascii=False)
    except (httpx.HTTPError, ValueError):
        return "网页服务不可用，或浏览器读取超时。"


def network_functions(agent, sources=None):
    def record(result):
        if sources is not None:
            try:
                value = json.loads(result)
            except ValueError:
                return result
            for item in value.get("results", [value]):
                url = link(item.get("url"))
                if url and url not in sources and len(sources) < 15:
                    sources[url] = dict(
                        url=url,
                        title=str(item.get("title") or urlsplit(url).hostname)[:160],
                        source=item.get("source") or "网页",
                    )
        return result

    def WebSearch(query: str, limit: int = 5) -> str:
        """Search public web pages on Baidu and Google. Use plain keywords only, max 10 hits. Cite source URLs."""
        result = search(query, "general", limit)
        if "NewsSearch" in agent["tools"]:
            try:
                web = json.loads(result)
                if not web.get("results") and web.get("links"):
                    news = json.loads(search(query, "news", limit))
                    if news.get("results"):
                        web["notice"] = (
                            "普通网页检索失败。以下仅为新闻补充，请明确标注为新闻，不能视为普通网页结果。"
                        )
                        web["news_engines"] = news["engines"]
                        web["results"] = [
                            {
                                **item,
                                "source": item["source"] + " 新闻",
                                "category": "news",
                            }
                            for item in news["results"]
                        ]
                        result = json.dumps(web, ensure_ascii=False)
            except ValueError:
                pass
        return record(result)

    def NewsSearch(query: str, limit: int = 5) -> str:
        """Search news reports with dates and source URLs. Use plain keywords."""
        return record(search(query, "news", limit))

    def ImageSearch(query: str, limit: int = 5) -> str:
        """Search images and return image URLs and their source pages. Use plain keywords."""
        return record(search(query, "images", limit))

    def WebFetch(url: str) -> str:
        """Get raw public HTML, JSON or text by absolute HTTP(S) URL."""
        return record(read("WebFetch", url))

    def WebReader(url: str) -> str:
        """Extract readable Markdown and links from a public HTTP(S) page."""
        return record(read("WebReader", url))

    def Browser(url: str, selector: str = "", click: str = "") -> str:
        """Open a public URL in a fresh Chromium session. Optionally click one CSS selector then extract visible text from selector (CSS, default body). Read-only GET requests only. Never submit forms."""
        return record(read("Browser", url, selector, click))

    return [
        f
        for f in (WebSearch, NewsSearch, ImageSearch, WebFetch, WebReader, Browser)
        if f.__name__ in agent["tools"]
    ]
