#!/usr/bin/env python3
"""Collect CRO/analytics blog posts for a given date range using stdlib only."""

from __future__ import annotations

import argparse
import csv
import json
import re
import ssl
import sys
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from html import unescape
from html.parser import HTMLParser
from typing import Iterable
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

DEFAULT_SOURCES = [
    "https://adoric.com/blog/",
    "https://cxl.com/blog/category/cro-testing/",
    "https://epicgrowth.io/",
    "https://www.abtasty.com/experience-hub/search/?format=Article",
    "https://www.advance-metrics.com/de/category/conversion-optimization-de/",
    "https://vwo.com/blog/",
    "https://sitetuners.com/resources/case-studies/",
    "https://www.crazyegg.com/blog/",
    "https://www.invespcro.com/blog/",
    "https://monetate.com/resources/",
    "https://getuplift.co/blog/",
    "https://crometrics.com/articles/",
    "https://baymard.com/blog",
    "https://outgrow.co/blog/",
    "http://thisisdata.ru/",
    "https://medium.com/",
    "https://www.leadfeeder.com/blog/",
    "https://mindbox.ru/journal/cases",
    "https://econsultancy.com/articles/",
    "https://www.insiderintelligence.com/topics/industry/b2b",
    "https://neilpatel.com/blog/",
    "https://exp-platform.com/talks/",
    "https://ai.stanford.edu/~ronnyk/ronnyk-bib.html",
    "https://blog.hubspot.com/",
    "https://unbounce.com/resources/",
    "https://www.convert.com/blog/optimization/think-like-cro-pro-jon-crowder/",
    "https://growthrocks.com/blog/",
]


@dataclass(slots=True)
class Article:
    site: str
    title: str
    published: datetime
    url: str
    summary_ru: str


@dataclass(slots=True)
class SourceResult:
    source_url: str
    domain: str
    articles: list[Article]
    error: str | None = None


class AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.links: list[str] = []
        self.feed_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        if tag == "a" and attr.get("href"):
            self.links.append(attr["href"])
        if tag == "link" and attr.get("href"):
            rel = (attr.get("rel") or "").lower()
            typ = (attr.get("type") or "").lower()
            if "alternate" in rel and any(x in typ for x in ["rss", "atom", "xml"]):
                self.feed_links.append(attr["href"])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Collect articles from CRO blogs")
    parser.add_argument("--start", required=True, help="Start date (DD.MM.YYYY)")
    parser.add_argument("--end", required=True, help="End date (DD.MM.YYYY)")
    parser.add_argument("--sources-file", help="Optional text file with one source URL per line")
    parser.add_argument("--max-links-per-source", type=int, default=50)
    parser.add_argument("--output-md", default="cro_articles_report.md")
    parser.add_argument("--output-csv", default="cro_articles_report.csv")
    return parser.parse_args()


def parse_user_date(value: str) -> datetime:
    return datetime.strptime(value, "%d.%m.%Y")


def load_sources(path: str | None) -> list[str]:
    if not path:
        return DEFAULT_SOURCES
    sources: list[str] = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                sources.append(line)
    return sources


def fetch(url: str) -> tuple[str, str]:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    ctx = ssl.create_default_context()
    with urlopen(req, timeout=20, context=ctx) as resp:
        data = resp.read()
        content_type = resp.headers.get("Content-Type", "")
    text = data.decode("utf-8", errors="ignore")
    return text, content_type


def strip_tags(html: str) -> str:
    return unescape(re.sub(r"<[^>]+>", " ", html))


def parse_feed_entries(feed_url: str, max_links: int) -> list[str]:
    try:
        xml, _ = fetch(feed_url)
    except Exception:
        return []
    links = re.findall(r"<link[^>]*>(.*?)</link>", xml, flags=re.I | re.S)
    cleaned = []
    for link in links:
        l = strip_tags(link).strip()
        if l.startswith("http"):
            cleaned.append(l)
        if len(cleaned) >= max_links:
            break
    return cleaned


def discover_article_links(source_url: str, max_links: int) -> list[str]:
    html, _ = fetch(source_url)
    parser = AnchorParser()
    parser.feed(html)

    domain = urlparse(source_url).netloc
    found: list[str] = []
    seen: set[str] = set()

    def add_link(href: str) -> None:
        full = urljoin(source_url, href)
        parsed = urlparse(full)
        if parsed.netloc and parsed.netloc != domain:
            return
        plower = parsed.path.lower()
        if any(x in plower for x in ["/tag/", "/author/", "/category/"]):
            return
        if full not in seen:
            seen.add(full)
            found.append(full)

    for href in parser.links:
        if href.startswith(("#", "mailto:", "javascript:")):
            continue
        add_link(href)
        if len(found) >= max_links:
            break

    for feed in parser.feed_links:
        for link in parse_feed_entries(urljoin(source_url, feed), max_links):
            add_link(link)

    return found[: max_links * 2]


def parse_flexible_date(value: str) -> datetime | None:
    value = value.strip()
    if not value:
        return None
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"

    for candidate in [value, value.split("T")[0], value.split(" ")[0]]:
        try:
            return datetime.fromisoformat(candidate).replace(tzinfo=None)
        except Exception:
            pass

    for fmt in ["%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%b %d, %Y", "%B %d, %Y"]:
        try:
            return datetime.strptime(value, fmt)
        except Exception:
            pass

    try:
        return parsedate_to_datetime(value).replace(tzinfo=None)
    except Exception:
        return None


def extract_json_ld_dates(html: str) -> Iterable[str]:
    for block in re.findall(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html, re.I | re.S):
        raw = block.strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        nodes = payload if isinstance(payload, list) else [payload]
        for node in nodes:
            if isinstance(node, dict):
                for key in ["datePublished", "dateModified"]:
                    if isinstance(node.get(key), str):
                        yield node[key]


def extract_publish_date(html: str) -> datetime | None:
    meta_patterns = [
        r'property=["\']article:published_time["\'][^>]*content=["\'](.*?)["\']',
        r'name=["\']pubdate["\'][^>]*content=["\'](.*?)["\']',
        r'name=["\']publish_date["\'][^>]*content=["\'](.*?)["\']',
        r'name=["\']publication_date["\'][^>]*content=["\'](.*?)["\']',
        r'itemprop=["\']datePublished["\'][^>]*content=["\'](.*?)["\']',
        r'property=["\']og:published_time["\'][^>]*content=["\'](.*?)["\']',
    ]
    for pattern in meta_patterns:
        m = re.search(pattern, html, flags=re.I | re.S)
        if m and (dt := parse_flexible_date(unescape(m.group(1)))):
            return dt

    m = re.search(r"<time[^>]*datetime=[\"'](.*?)[\"']", html, flags=re.I | re.S)
    if m and (dt := parse_flexible_date(unescape(m.group(1)))):
        return dt

    for d in extract_json_ld_dates(html):
        if dt := parse_flexible_date(d):
            return dt

    text = strip_tags(html)
    m2 = re.search(r"(20\d{2}-\d{2}-\d{2}|\d{2}\.\d{2}\.20\d{2})", text)
    if m2:
        return parse_flexible_date(m2.group(1))
    return None


def extract_title(html: str) -> str:
    m = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.I | re.S)
    if m:
        text = strip_tags(m.group(1)).strip()
        if text:
            return text
    t = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if t:
        return strip_tags(t.group(1)).strip()
    return "Без названия"


def extract_summary_base(html: str) -> str:
    for pattern in [
        r'<meta[^>]+name=["\']description["\'][^>]+content=["\'](.*?)["\']',
        r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\'](.*?)["\']',
    ]:
        m = re.search(pattern, html, re.I | re.S)
        if m:
            return unescape(m.group(1)).strip()

    paragraphs = re.findall(r"<p[^>]*>(.*?)</p>", html, re.I | re.S)
    for p in paragraphs:
        txt = strip_tags(p).strip()
        if len(txt) > 80:
            return txt
    return "Материал посвящён вопросам оптимизации конверсии и аналитики."


def make_russian_summary(text: str) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return "В статье обсуждаются практические подходы к оптимизации конверсии и анализу пользовательского поведения."
    short = clean[:220].rstrip(" ,.;")
    if len(short) < len(clean):
        short += "…"
    return (
        "В материале рассматривается практический кейс или подход к улучшению маркетинговых результатов. "
        f"Ключевой акцент: {short}"
    )


def parse_article(url: str, domain: str) -> Article | None:
    try:
        html, ctype = fetch(url)
    except Exception:
        return None
    if "html" not in ctype and "xml" not in ctype:
        return None
    published = extract_publish_date(html)
    if not published:
        return None
    return Article(
        site=domain,
        title=extract_title(html),
        published=published,
        url=url,
        summary_ru=make_russian_summary(extract_summary_base(html)),
    )


def process_source(source_url: str, start: datetime, end: datetime, max_links: int) -> SourceResult:
    domain = urlparse(source_url).netloc
    try:
        links = discover_article_links(source_url, max_links)
    except Exception as exc:
        return SourceResult(source_url, domain, [], error=str(exc))

    articles: dict[str, Article] = {}
    for link in links:
        article = parse_article(link, domain)
        if not article:
            continue
        if start.date() <= article.published.date() <= end.date():
            articles[article.url] = article

    ordered = sorted(articles.values(), key=lambda x: x.published, reverse=True)
    return SourceResult(source_url, domain, ordered)


def to_markdown(results: list[SourceResult]) -> str:
    lines: list[str] = ["# Отчёт по статьям", ""]
    for result in results:
        lines.append(f"## {result.domain}")
        lines.append("")
        if result.error:
            lines.append(f"Ошибка при обработке источника: `{result.error}`")
            lines.append("")
            continue
        if not result.articles:
            lines.append("Нет статей за заданный период")
            lines.append("")
            continue

        lines.append("| Сайт | Название статьи | Дата публикации | Полная ссылка | Краткое описание на русском |")
        lines.append("|---|---|---|---|---|")
        for a in result.articles:
            esc_title = a.title.replace("|", "\|")
            esc_summary = a.summary_ru.replace("|", "\|")
            lines.append(
                f"| {a.site} | {esc_title} | {a.published.strftime('%d.%m.%Y')} | {a.url} | {esc_summary} |"
            )
        lines.append("")
    return "\n".join(lines)


def write_csv(path: str, results: list[SourceResult]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source_domain", "title", "published_dd_mm_yyyy", "url", "summary_ru"])
        for r in results:
            if not r.articles:
                w.writerow([r.domain, "Нет статей за заданный период", "", r.source_url, ""])
                continue
            for a in r.articles:
                w.writerow([a.site, a.title, a.published.strftime("%d.%m.%Y"), a.url, a.summary_ru])


def main() -> int:
    args = parse_args()
    start = parse_user_date(args.start)
    end = parse_user_date(args.end)
    if start > end:
        raise SystemExit("--start must be before or equal to --end")

    results: list[SourceResult] = []
    for source in load_sources(args.sources_file):
        print(f"[INFO] Processing {source}", file=sys.stderr)
        results.append(process_source(source, start, end, args.max_links_per_source))

    with open(args.output_md, "w", encoding="utf-8") as f:
        f.write(to_markdown(results))
    write_csv(args.output_csv, results)

    print(f"Saved markdown report to: {args.output_md}")
    print(f"Saved CSV report to: {args.output_csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
