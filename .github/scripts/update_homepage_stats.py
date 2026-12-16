import json
import re
import sys
from datetime import datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


HOMEPAGE = "https://physicsfundamentalsinfo.com/"
HOST = "physicsfundamentalsinfo.com"
BLOG_POSTS = HOMEPAGE + "blog/wp-json/wp/v2/posts?per_page=3&orderby=date&order=desc&_fields=date,link,title"
README = Path(__file__).resolve().parents[2] / "README.md"
LATEST_COUNT = 3
RESOURCES = (
    ("In-depth Articles", "blog/"),
    ("Worked Problems", "resources.html"),
    ("Interactive Labs", "labs/"),
    ("Calculators", "calculators/"),
)
JSON_LD = re.compile(
    r'''<script\b[^>]*\btype\s*=\s*["']application/ld\+json["'][^>]*>(.*?)</script\s*>''',
    re.IGNORECASE | re.DOTALL,
)


class HomepageStatsParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.div_depth = 0
        self.parts = []
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag != "div":
            return
        if self.div_depth:
            self.div_depth += 1
        elif "hero-stats" in (dict(attrs).get("class") or "").split():
            self.div_depth = 1
            self.parts = []

    def handle_data(self, data):
        if self.div_depth and data.strip():
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "div" and self.div_depth:
            self.div_depth -= 1
            if self.div_depth == 0:
                self.blocks.append(" ".join(" ".join(self.parts).split()))


def parse_totals(html):
    parser = HomepageStatsParser()
    parser.feed(html)
    parser.close()
    if len(parser.blocks) != 1:
        raise ValueError("Expected one homepage counter block.")

    number = r"([1-9][0-9]*(?:,[0-9]{3})*\+?)"
    labels = " ".join(f"{number} {re.escape(label)}" for label, _ in RESOURCES)
    match = re.fullmatch(labels, parser.blocks[0])
    if match is None:
        raise ValueError("Could not verify all four homepage counters.")
    return match.groups()


def fetch(url):
    request = Request(url, headers={"User-Agent": "PhysicsFundamentals GitHub README updater"})
    with urlopen(request, timeout=15) as response:
        if not is_site_url(response.geturl()):
            raise ValueError("Unexpected site redirect.")
        return response.read().decode(response.headers.get_content_charset() or "utf-8")


def is_site_url(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc == HOST


def is_page(url, section, *, nested=False):
    parts = urlsplit(url)
    slug = r"[a-z0-9-]+"
    path = rf"/{section}/(?:{slug}/)*{slug}/?" if nested else rf"/{section}/{slug}/?"
    return (
        is_site_url(url)
        and not parts.query
        and not parts.fragment
        and re.fullmatch(path, parts.path) is not None
    )


def sitemap_pages(xml):
    root = ElementTree.fromstring(xml)
    return [
        (entry.findtext("{*}loc", ""), entry.findtext("{*}lastmod", ""))
        for entry in root.findall("{*}url")
    ]


def schema_items(value):
    if isinstance(value, list):
        for item in value:
            yield from schema_items(item)
    if isinstance(value, dict):
        yield value
        yield from schema_items(value.get("@graph"))


def tool_metadata(html, url):
    for block in JSON_LD.findall(html):
        for item in schema_items(json.loads(block)):
            article_url = item.get("url")
            if (
                item.get("@type") == "Article"
                and isinstance(article_url, str)
                and article_url.rstrip("/") == url.rstrip("/")
            ):
                published = datetime.fromisoformat(item["datePublished"]).date()
                return published, item["headline"]
    raise ValueError(f"Missing publication metadata for {url}.")


def latest_tools(pages, section):
    candidates = {
        url: datetime.fromisoformat(modified).date()
        for url, modified in pages
        if is_page(url, section)
    }
    latest = []
    for url, modified in sorted(candidates.items(), key=lambda item: (-item[1].toordinal(), item[0])):
        # Older sitemap entries cannot outrank this publication date.
        if len(latest) == LATEST_COUNT and modified < latest[-1][0]:
            break
        published, title = tool_metadata(fetch(url), url)
        if published > modified:
            raise ValueError(f"Publication date is newer than sitemap lastmod for {url}.")
        latest.append((published, url, title))
        latest.sort(key=lambda item: (-item[0].toordinal(), item[1]))
        latest = latest[:LATEST_COUNT]

    return render_links([(title, url) for _, url, title in latest])


def latest_blog_posts(json_text):
    posts = json.loads(json_text)
    links = [(post["title"]["rendered"], post["link"]) for post in posts]
    if any(not is_page(url, "blog", nested=True) for _, url in links):
        raise ValueError("Unexpected article URL.")
    if len({url for _, url in links}) != LATEST_COUNT:
        raise ValueError("Expected three distinct blog posts.")
    return render_links(links)


def render_links(links):
    if len(links) != LATEST_COUNT:
        raise ValueError("Expected three recent pages.")
    bullets = []
    for title, url in links:
        title = " ".join(unescape(title).split())
        if not title:
            raise ValueError(f"Missing title for {url}.")
        title = re.sub(r"([\\\[\]*_`<>&])", r"\\\1", title)
        bullets.append(f"- [{title}]({url})")
    return bullets


def replace_section(readme, name, bullets):
    start = f"<!-- {name}:start -->"
    end = f"<!-- {name}:end -->"
    before, _, section = readme.partition(start)
    _, ending, after = section.partition(end)
    if readme.count(start) != 1 or readme.count(end) != 1 or not ending:
        raise ValueError(f"Expected one pair of {name} markers in order.")
    return "\n".join((before + start, *bullets, end + after))


def render_totals(totals):

    bullets = []
    for (label, path), value in zip(RESOURCES, totals, strict=True):
        count = int(value.removesuffix("+").replace(",", ""))
        suffix = "+" if value.endswith("+") else ""
        bullets.append(f"- **{count:,}{suffix}** [{label.lower()}]({HOMEPAGE}{path})")

    return bullets


def refresh(readme):
    sections = {
        "homepage-stats": lambda: render_totals(parse_totals(fetch(HOMEPAGE))),
        "latest-blog-posts": lambda: latest_blog_posts(fetch(BLOG_POSTS)),
    }
    try:
        pages = sitemap_pages(fetch(HOMEPAGE + "sitemap.xml"))
    except (OSError, ValueError, ElementTree.ParseError) as error:
        print(f"Kept previous simulators and calculators: {error}", file=sys.stderr)
    else:
        sections["latest-simulators"] = lambda: latest_tools(pages, "labs")
        sections["latest-calculators"] = lambda: latest_tools(pages, "calculators")

    refreshed = 0
    for name, generate in sections.items():
        try:
            readme = replace_section(readme, name, generate())
            refreshed += 1
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Kept previous {name}: {error}", file=sys.stderr)
    if not refreshed:
        raise SystemExit("Could not verify any README sections.")
    return readme


def main():
    previous = README.read_text(encoding="utf-8")
    updated = refresh(previous)
    if updated != previous:
        README.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    main()
