import os
import unittest
from html.parser import HTMLParser
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


class Listing(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.links = {}
        self.recipes = []
        self.feed(response.get_data(as_text=True))

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        attrs = dict(attrs)
        if "rel" in attrs:
            self.links[attrs["rel"]] = attrs["href"]
        if attrs.get("class") == "result-name":
            self.recipes.append(attrs["href"].rsplit("/", 1)[1])


class PaginationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        with patch.dict(os.environ, FLASK_COOKBOOK_LOCATION=folder.name,
                        FLASK_BASE_URL="http://localhost", clear=True):
            from cookbook.main import app, book
        cls.client = app.test_client()
        cls.book = book

    def setUp(self):
        from cookbook.cookbook.recipev2 import RecipeMeta, RecipeV2

        recipes = []
        for i in reversed(range(42)):
            meta = RecipeMeta()
            meta.name = "Soup"
            meta.raw_id = meta.id = f"soup-{i:02}"
            meta.hide_from_all = i == 0
            meta.tags = ["salt & pepper"] if i < 21 else []
            recipes.append(RecipeV2(meta, []))
        languages = patch.dict(self.book.by_language, {"en": recipes, "de": recipes})
        languages.start()
        self.addCleanup(languages.stop)

    def test_all_filters_then_splits_in_stable_order(self):
        first = Listing(self.client.get("/en/all"))
        self.assertNotIn("prev", first.links)
        second = Listing(self.client.get(first.links["next"]))
        last = Listing(self.client.get(second.links["next"]))
        self.assertEqual([len(page.recipes) for page in (first, second, last)], [20, 20, 1])
        self.assertEqual(first.recipes + second.recipes + last.recipes,
                         [f"soup-{i:02}" for i in range(1, 42)])
        self.assertNotIn("next", last.links)
        self.assertEqual(Listing(self.client.get(last.links["prev"])).recipes, second.recipes)

    def test_search_keeps_language_and_query(self):
        query = "tag:'salt & pepper'"
        first = Listing(self.client.get("/de/search", query_string={"query": query}))
        link = urlsplit(first.links["next"])
        self.assertEqual(link.path, "/de/search")
        self.assertEqual(parse_qs(link.query), {"query": [query], "page": ["2"]})
        second = Listing(self.client.get(first.links["next"]))
        self.assertEqual(second.recipes, ["soup-20"])

    def test_links_honor_mount_point_and_language(self):
        response = self.client.get("/de/all", environ_overrides={"SCRIPT_NAME": "/recipes"})
        self.assertEqual(Listing(response).links["next"], "/recipes/de/all?page=2")
        self.assertIn(">Weiter</a>", response.get_data(as_text=True))
        self.assertIn('itemprop="numberOfItems" content="41"', response.get_data(as_text=True))

    def test_empty_results_and_single_page_have_no_links(self):
        self.book.by_language["en"] = self.book.by_language["en"][:20]
        for path in ("/en/search?query=tag:missing", "/en/recipe/missing", "/en/all"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertFalse(Listing(response).links)

    def test_invalid_pages(self):
        for page in ("0", "-1", "four", "4"):
            with self.subTest(page=page):
                self.assertEqual(self.client.get("/en/all?page=" + page).status_code, 404)
