import re
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen


HOMEPAGE = "https://physicsfundamentalsinfo.com/"
README = Path(__file__).resolve().parents[2] / "README.md"
START = "<!-- homepage-stats:start -->"
END = "<!-- homepage-stats:end -->"
RESOURCES = (
    ("In-depth Articles", "blog/"),
    ("Worked Problems", "resources.html"),
    ("Interactive Labs", "labs/"),
    ("Calculators", "calculators/"),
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


def render_readme(readme, totals):
    before, _, section = readme.partition(START)
    _, end, after = section.partition(END)
    if readme.count(START) != 1 or readme.count(END) != 1 or not end:
        raise ValueError("Expected one pair of README counter markers in order.")

    bullets = []
    for (label, path), value in zip(RESOURCES, totals, strict=True):
        count = int(value.removesuffix("+").replace(",", ""))
        suffix = "+" if value.endswith("+") else ""
        bullets.append(f"- **{count:,}{suffix}** [{label.lower()}]({HOMEPAGE}{path})")

    return "\n".join((before + START, *bullets, END + after))


def main():
    request = Request(HOMEPAGE, headers={"User-Agent": "PhysicsFundamentals GitHub README updater"})
    try:
        with urlopen(request, timeout=30) as response:
            html = response.read().decode(response.headers.get_content_charset() or "utf-8")
        totals = parse_totals(html)
        previous = README.read_text(encoding="utf-8")
        updated = render_readme(previous, totals)
        if updated != previous:
            README.write_text(updated, encoding="utf-8")
    except (OSError, ValueError) as error:
        raise SystemExit(f"Homepage refresh failed: {error}") from error


if __name__ == "__main__":
    main()
