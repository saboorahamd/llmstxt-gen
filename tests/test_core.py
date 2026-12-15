import unittest

from llmstxt_gen.core import (
    GenerateError, Page, build_llms_txt, generate, normalize_url,
    parse_sitemap, section_for, strip_site_suffix,
)


def html(title, desc="", extra=""):
    meta = f'<meta name="description" content="{desc}">' if desc else ""
    return f"<html><head><title>{title}</title>{meta}{extra}</head><body></body></html>"


def make_fetcher(site):
    def fetcher(url):
        value = site.get(url)
        if value is None:
            return None
        if isinstance(value, tuple):
            return value
        return value, "text/html; charset=utf-8"
    return fetcher


def xml(*urls):
    body = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    return (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + body + "</urlset>",
        "application/xml",
    )


class HelperTests(unittest.TestCase):
    def test_normalize_url(self):
        self.assertEqual(normalize_url("HTTPS://Example.com/a/#top"), "https://example.com/a")
        self.assertEqual(normalize_url("/x", base="https://example.com/y/"), "https://example.com/x")
        self.assertIsNone(normalize_url("mailto:hi@example.com"))

    def test_section_for(self):
        self.assertEqual(section_for("https://e.com/"), "Main")
        self.assertEqual(section_for("https://e.com/about"), "Main")
        self.assertEqual(section_for("https://e.com/case-studies/one"), "Case Studies")

    def test_strip_site_suffix(self):
        self.assertEqual(strip_site_suffix("Pricing | Acme", "Acme"), "Pricing")
        self.assertEqual(strip_site_suffix("Acme - Pricing", "Acme"), "Pricing")
        self.assertEqual(strip_site_suffix("Acme", "Acme"), "Acme")

    def test_parse_sitemap_index_and_entities(self):
        index = '<sitemapindex xmlns="x"><sitemap><loc>https://e.com/a.xml</loc></sitemap></sitemapindex>'
        self.assertEqual(parse_sitemap(index), ([], ["https://e.com/a.xml"]))
        self.assertEqual(parse_sitemap('<!DOCTYPE a [<!ENTITY x "y">]><urlset/>'), ([], []))

    def test_build_llms_txt(self):
        out = build_llms_txt(
            "Acme", "We make things.",
            [Page("https://e.com/", "Home"), Page("https://e.com/blog/a", "A [post]", "About A")],
        )
        self.assertTrue(out.startswith("# Acme\n\n> We make things.\n"))
        self.assertIn("## Main", out)
        self.assertIn("## Blog", out)
        self.assertIn("- [A post](https://e.com/blog/a): About A", out)


class GenerateTests(unittest.TestCase):
    def test_from_sitemap(self):
        site = {
            "https://e.com/": html("Acme | Home", "We make things."),
            "https://e.com/sitemap.xml": xml(
                "https://e.com/", "https://e.com/about", "https://e.com/blog/one",
                "https://other.com/x", "https://e.com/logo.png",
            ),
            "https://e.com/about": html("About | Acme", "Who we are."),
            "https://e.com/blog/one": html("First post | Acme", "Hello."),
        }
        out = generate("https://e.com", delay=0, fetcher=make_fetcher(site))
        self.assertIn("# Acme", out)
        self.assertIn("> We make things.", out)
        self.assertIn("- [About](https://e.com/about): Who we are.", out)
        self.assertIn("## Blog", out)
        self.assertNotIn("other.com", out)
        self.assertNotIn("logo.png", out)

    def test_crawl_fallback(self):
        site = {
            "https://e.com/": html("Acme", "", "") .replace(
                "<body></body>", '<body><a href="/about">a</a><a href="/blog/x/">b</a>'
                '<a href="https://other.com">c</a></body>'),
            "https://e.com/about": html("About"),
            "https://e.com/blog/x": html("Post X"),
        }
        out = generate("e.com", delay=0, fetcher=make_fetcher(site))
        self.assertIn("(https://e.com/about)", out)
        self.assertIn("(https://e.com/blog/x)", out)
        self.assertNotIn("other.com", out)

    def test_robots_disallow(self):
        site = {
            "https://e.com/": html("Acme"),
            "https://e.com/robots.txt": ("User-agent: *\nDisallow: /private\n", "text/plain"),
            "https://e.com/sitemap.xml": xml("https://e.com/private/x", "https://e.com/ok"),
            "https://e.com/ok": html("Ok"),
            "https://e.com/private/x": html("Secret"),
        }
        fetcher = make_fetcher(site)
        out = generate("https://e.com", delay=0, fetcher=fetcher)
        self.assertIn("(https://e.com/ok)", out)
        self.assertNotIn("private", out)
        out = generate("https://e.com", delay=0, respect_robots=False, fetcher=fetcher)
        self.assertIn("(https://e.com/private/x)", out)

    def test_noindex_and_exclude_and_limit(self):
        site = {
            "https://e.com/": html("Acme"),
            "https://e.com/sitemap.xml": xml(
                "https://e.com/hidden", "https://e.com/tag/a", "https://e.com/p1", "https://e.com/p2"),
            "https://e.com/hidden": html("Hidden", "", '<meta name="robots" content="noindex,follow">'),
            "https://e.com/tag/a": html("Tag"),
            "https://e.com/p1": html("P1"),
            "https://e.com/p2": html("P2"),
        }
        fetcher = make_fetcher(site)
        out = generate("https://e.com", delay=0, exclude=["/tag/*"], fetcher=fetcher)
        self.assertNotIn("hidden", out)
        self.assertNotIn("/tag/", out)
        out = generate("https://e.com", delay=0, max_pages=2, fetcher=fetcher)
        self.assertEqual(out.count("- ["), 2)

    def test_homepage_failure(self):
        with self.assertRaises(GenerateError):
            generate("https://e.com", delay=0, fetcher=make_fetcher({}))


if __name__ == "__main__":
    unittest.main()
