"""Core logic: discover pages, read their metadata, build an llms.txt file.

Standard library only. All network access goes through a ``fetcher`` function,
so the logic can be tested offline.
"""
from __future__ import annotations

import fnmatch
import gzip
import http.client
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Callable, Dict, Iterable, List, Optional, Tuple
from xml.etree import ElementTree as ET

USER_AGENT = "llmstxt-gen/0.1"

SKIP_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico", ".pdf", ".zip",
    ".gz", ".mp3", ".mp4", ".mov", ".avi", ".css", ".js", ".json", ".xml",
    ".woff", ".woff2", ".ttf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
)

# A fetcher takes a URL and returns (body_text, content_type) or None on failure.
Fetcher = Callable[[str], Optional[Tuple[str, str]]]


class GenerateError(Exception):
    """Raised when an llms.txt file cannot be generated."""


@dataclass
class Page:
    url: str
    title: str
    description: str = ""


# --------------------------------------------------------------------------
# Networking
# --------------------------------------------------------------------------

def fetch(url: str, timeout: int = 15) -> Optional[Tuple[str, str]]:
    """Download a URL. Returns (text, content_type) or None on any failure."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read(5_000_000)
            ctype = resp.headers.get("Content-Type", "") or ""
    except (urllib.error.URLError, http.client.HTTPException, ValueError, OSError):
        return None

    if url.endswith(".gz") or raw[:2] == b"\x1f\x8b":
        try:
            raw = gzip.decompress(raw)
        except OSError:
            return None

    charset = "utf-8"
    match = re.search(r"charset=([\w-]+)", ctype, re.I)
    if match:
        charset = match.group(1)
    try:
        return raw.decode(charset, errors="replace"), ctype
    except LookupError:
        return raw.decode("utf-8", errors="replace"), ctype


# --------------------------------------------------------------------------
# URL helpers
# --------------------------------------------------------------------------

def normalize_url(url: str, base: Optional[str] = None) -> Optional[str]:
    """Resolve, drop the fragment, lowercase the host, trim a trailing slash."""
    if base:
        url = urllib.parse.urljoin(base, url)
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    path = parts.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.lower(), path, parts.query, ""))


def site_root(url: str) -> str:
    if "://" not in url:
        url = "https://" + url
    parts = urllib.parse.urlsplit(url)
    if not parts.netloc:
        raise GenerateError(f"Not a valid URL: {url}")
    return f"{parts.scheme}://{parts.netloc.lower()}/"


def section_for(url: str) -> str:
    """Group pages by their first path segment ('/blog/post' -> 'Blog')."""
    path = urllib.parse.urlsplit(url).path.strip("/")
    if not path or "/" not in path:
        return "Main"
    return re.sub(r"[-_]+", " ", path.split("/")[0]).strip().title() or "Main"


def strip_site_suffix(title: str, site_name: str) -> str:
    """Remove ' | Site Name' style suffixes/prefixes from a page title."""
    if not site_name:
        return title
    low_title, low_name = title.lower(), site_name.lower()
    for sep in (" | ", " - ", " \u2013 ", " \u2014 ", " \u00b7 ", " : "):
        if low_title.endswith(sep + low_name):
            cut = title[: -(len(sep) + len(site_name))].strip()
            return cut or title
        if low_title.startswith(low_name + sep):
            cut = title[len(site_name) + len(sep):].strip()
            return cut or title
    return title


# --------------------------------------------------------------------------
# HTML and sitemap parsing
# --------------------------------------------------------------------------

class PageParser(HTMLParser):
    """Collects the title, descriptions, robots directive and links of a page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.h1 = ""
        self.description = ""
        self.og_title = ""
        self.og_description = ""
        self.og_site_name = ""
        self.noindex = False
        self.links: List[str] = []
        self._in_title = False
        self._in_h1 = False
        self._title_done = False
        self._h1_done = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "title" and not self._title_done:
            self._in_title = True
        elif tag == "h1" and not self._h1_done:
            self._in_h1 = True
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "meta":
            name = a.get("name", "").lower()
            prop = a.get("property", "").lower()
            content = a.get("content", "").strip()
            if name == "description":
                self.description = content
            elif name == "robots" and "noindex" in content.lower():
                self.noindex = True
            elif prop == "og:title":
                self.og_title = content
            elif prop == "og:description":
                self.og_description = content
            elif prop == "og:site_name":
                self.og_site_name = content

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._in_title, self._title_done = False, True
        elif tag == "h1" and self._in_h1:
            self._in_h1, self._h1_done = False, True

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif self._in_h1:
            self.h1 += data


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_sitemap(xml_text: str) -> Tuple[List[str], List[str]]:
    """Return (page_urls, child_sitemap_urls) from sitemap XML."""
    if "<!ENTITY" in xml_text:  # refuse entity tricks in untrusted XML
        return [], []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return [], []
    kind = root.tag.rsplit("}", 1)[-1]
    locs = [
        (el.text or "").strip()
        for el in root.iter()
        if el.tag.rsplit("}", 1)[-1] == "loc" and (el.text or "").strip()
    ]
    if kind == "sitemapindex":
        return [], locs
    return locs, []


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------

def _escape_title(title: str) -> str:
    return re.sub(r"[\[\]]", "", title)


def _shorten(text: str, limit: int = 160) -> str:
    text = _clean(text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:") + "\u2026"


def build_llms_txt(name: str, summary: str, pages: Iterable[Page]) -> str:
    """Render pages in the llms.txt format (H1, blockquote, H2 sections of links)."""
    lines = [f"# {name}", ""]
    if summary:
        lines += [f"> {_shorten(summary, 300)}", ""]

    sections: Dict[str, List[Page]] = {}
    for page in pages:
        sections.setdefault(section_for(page.url), []).append(page)

    order = (["Main"] if "Main" in sections else []) + sorted(k for k in sections if k != "Main")
    for section in order:
        lines += [f"## {section}", ""]
        for page in sections[section]:
            entry = f"- [{_escape_title(page.title)}]({page.url})"
            if page.description:
                entry += f": {_shorten(page.description)}"
            lines.append(entry)
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# --------------------------------------------------------------------------
# Main entry point
# --------------------------------------------------------------------------

def generate(
    url: str,
    max_pages: int = 50,
    exclude: Iterable[str] = (),
    delay: float = 0.5,
    name: Optional[str] = None,
    summary: Optional[str] = None,
    respect_robots: bool = True,
    fetcher: Fetcher = fetch,
) -> str:
    """Build llms.txt content for the site at ``url``."""
    base = site_root(url)
    host = urllib.parse.urlsplit(base).netloc
    exclude = tuple(exclude)
    cache: Dict[str, Optional[PageParser]] = {}

    def load(page_url: str) -> Optional[PageParser]:
        if page_url in cache:
            return cache[page_url]
        if cache and delay:
            time.sleep(delay)
        result = fetcher(page_url)
        parsed: Optional[PageParser] = None
        if result:
            body, ctype = result
            if not ctype or "html" in ctype.lower():
                parsed = PageParser()
                try:
                    parsed.feed(body)
                except Exception:  # malformed HTML: keep what was parsed
                    pass
        cache[page_url] = parsed
        return parsed

    robots = None
    robots_sitemaps: List[str] = []
    if respect_robots:
        res = fetcher(base + "robots.txt")
        if res:
            robots = urllib.robotparser.RobotFileParser()
            robots.parse(res[0].splitlines())
            robots_sitemaps = robots.site_maps() or []

    def ok(candidate: str) -> bool:
        parts = urllib.parse.urlsplit(candidate)
        if parts.netloc != host:
            return False
        if parts.path.lower().endswith(SKIP_EXTENSIONS):
            return False
        if any(fnmatch.fnmatch(parts.path, pat) for pat in exclude):
            return False
        if robots and not robots.can_fetch(USER_AGENT, candidate):
            return False
        return True

    home = load(base)
    if home is None:
        raise GenerateError(f"Could not fetch the homepage: {base}")

    # 1) Prefer sitemaps. 2) Fall back to crawling links from the homepage.
    candidates: List[str] = []
    to_read = list(robots_sitemaps) or [base + "sitemap.xml"]
    read, seen = 0, set()
    while to_read and read < 20:
        sm_url = to_read.pop(0)
        if sm_url in seen:
            continue
        seen.add(sm_url)
        read += 1
        res = fetcher(sm_url)
        if not res:
            continue
        pages_found, children = parse_sitemap(res[0])
        candidates += pages_found
        to_read += children

    normalized: List[str] = []
    for c in candidates:
        n = normalize_url(c)
        if n and n not in normalized and ok(n):
            normalized.append(n)

    if not normalized:
        queue, queued = [base], {base}
        while queue and len(normalized) < max_pages + 10:
            current = queue.pop(0)
            parsed = load(current)
            if parsed is None:
                continue
            normalized.append(current)
            for href in parsed.links:
                n = normalize_url(href, base=current)
                if n and n not in queued and ok(n):
                    queued.add(n)
                    queue.append(n)

    ordered = [base] + [u for u in normalized if u != base]

    site_name = _clean(name or home.og_site_name)
    if not site_name:
        first = re.split(r"\s+[|\-\u2013\u2014\u00b7]\s+", _clean(home.title))[0]
        site_name = first or host
    site_summary = _clean(summary or home.description or home.og_description)

    pages: List[Page] = []
    for page_url in ordered:
        if len(pages) >= max_pages:
            break
        parsed = load(page_url)
        if parsed is None or parsed.noindex:
            continue
        title = _clean(parsed.title) or _clean(parsed.og_title) or _clean(parsed.h1)
        if not title:
            title = page_url.rstrip("/").rsplit("/", 1)[-1] or host
        title = strip_site_suffix(title, site_name)
        pages.append(Page(page_url, title, _clean(parsed.description or parsed.og_description)))

    return build_llms_txt(site_name, site_summary, pages)
