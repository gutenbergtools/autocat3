"""
test_feeds.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

Database-free tests for OPDS feeds, catalog queries and page handlers.

Run: python3 -m unittest opds_catalog.test_feeds -v

The publication fixture is a golden file built from _FIXTURE_ROW. After
changing the crosswalk, rebuild it by running the tests with:

    UPDATE_FIXTURE=1 python3 -m unittest opds_catalog.test_feeds

Updating is opt-in, so a normal test run still fails when the output
changes. Review the fixture diff before committing it.

"""

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import cherrypy

from OPDS2 import OPDSFeed, OPDS_MOUNT_CONFIG, _CACHE, _json_error_page, cached
from . import feeds
from .database import Catalog, QueryTimeout, request_budget
from .constants import OPDS_PUBLICATION_TYPE, SEASONAL_SHELVES, SortDirection
from .publications import crosswalk_opds
from .validation import validate_feed, validate_publication
from .request_helpers import flag, optional_int, sort_direction

_CATALOG = "https://www.gutenberg.org"
with Path(__file__).with_name("publication.fixture.json").open() as fixture:
    _PUBLICATION = json.load(fixture)

_FIXTURE_SUMMARY = (
    '"Pride and Prejudice" by Jane Austen is a novel published in 1813. '
    "It follows Elizabeth Bennet and Mr. Darcy. "
    "(This is an automatically generated summary.)"
)

# The mv_books_dc row behind publication.fixture.json. Keep the two in sync.
_FIXTURE_ROW = SimpleNamespace(
    book_id=1342, title="Pride and Prejudice", lang_codes=["en"],
    creator_ids=[68], creator_names=["Austen, Jane"], creator_roles=["Author"],
    creator_born_floor=[1775], creator_born_ceil=[1775],
    creator_died_floor=[1817], creator_died_ceil=[1817],
    release_date="1998-06-01", summary=[_FIXTURE_SUMMARY], publisher=None,
    subject_ids=[2578, 2514, 1702, 2487, 2489, 2906, 2481],
    subject_names=[
        "Courtship -- Fiction", "Domestic fiction", "England -- Fiction",
        "Love stories", "Sisters -- Fiction", "Social classes -- Fiction",
        "Young women -- Fiction",
    ],
    bookshelf_ids=[13, 653, 649, 645, 639, 40],
    bookshelf_names=[
        "Best Books Ever Listings", "British Literature",
        "Classics of Literature", "Novels", "Romance", "Harvard Classics",
    ],
    locc_codes=["PR"],
    format_filenames=["cache/epub/1342/pg1342-images-3.epub"],
    format_filetypes=["epub"],
    format_hr_filetypes=["EPUB3 (E-readers incl. Send-to-Kindle)"],
    format_mediatypes=["application/epub+zip"], format_extents=[24864457],
)


def write_publication_fixture():
    """Rewrite publication.fixture.json from _FIXTURE_ROW."""
    cherrypy.config["host"] = _CATALOG
    with patch(
        "opds_catalog.publications._locc_label",
        return_value="Language and Literatures",
    ):
        publication = crosswalk_opds(_FIXTURE_ROW)
    path = Path(__file__).with_name("publication.fixture.json")
    path.write_text(json.dumps(publication))


def setUpModule():
    # Feeds build absolute URLs from this config value.
    cherrypy.config["host"] = _CATALOG


def result_page(publications=None, total=None):
    publications = [_PUBLICATION] if publications is None else publications
    if total is None:
        total = len(publications)
    return {"results": publications, "page": 1, "page_size": 25,
            "total": total, "total_pages": 1}


def make_feed(result=None):
    """Wire a handler to a real query builder and stubbed database methods."""
    catalog = Catalog(None)
    catalog.execute = Mock(return_value=result or result_page())
    catalog.count = Mock(return_value=0)
    catalog.get_opds_facets = Mock(return_value={"subjects": [], "languages": []})
    catalog.get_locc_children = Mock(return_value=[])
    catalog.get_locc_label = Mock(return_value=None)
    catalog.bookshelf_counts = Mock(return_value={})
    feed = OPDSFeed()
    feed._catalog = catalog
    return feed, catalog


class RequestHelperTests(unittest.TestCase):
    def test_flag_optional_int_and_sort_direction(self):
        self.assertTrue(flag("1"))
        self.assertTrue(flag(" yes "))
        self.assertFalse(flag("0"))
        self.assertFalse(flag(None))
        self.assertEqual(optional_int("42"), 42)
        self.assertIsNone(optional_int("abc"))
        self.assertEqual(sort_direction("asc"), SortDirection.ASC)
        self.assertIsNone(sort_direction("sideways"))


class ListingTests(unittest.TestCase):
    def test_paging_is_clamped_and_capped(self):
        listing = feeds.Listing.from_request(page=-3, limit=500, lang="de")
        self.assertEqual((listing.page, listing.limit, listing.lang), (1, 100, "de"))
        self.assertEqual(feeds.Listing.from_request(page=99999, limit=25).page, 400)


class ResultsFeedTests(unittest.TestCase):
    def _feed(self, page, total_pages, **kwargs):
        result = {
            "page": page, "total_pages": total_pages, "total": 70,
            "page_size": 25, "results": [{"metadata": {"title": "A"}}],
        }
        urls = feeds.FeedUrls("/opds/search", {"limit": 25})
        return feeds.results_feed(urls, result, "/opds/", **kwargs)

    def _page_links(self, feed):
        return {
            link["rel"]: link["href"].rsplit("/", 1)[-1]
            for link in feed["links"]
            if link["rel"] in ("self", "first", "previous", "next", "last")
        }

    def test_page_links_at_middle_and_boundaries(self):
        links = self._page_links(self._feed(2, 3))
        self.assertEqual(links["previous"], "search?limit=25&page=1")
        self.assertEqual(links["next"], "search?limit=25&page=3")
        self.assertEqual(links["last"], "search?limit=25&page=3")
        self.assertEqual(set(self._page_links(self._feed(1, 5))), {"self", "next", "last"})
        self.assertEqual(
            set(self._page_links(self._feed(5, 5))), {"self", "first", "previous"}
        )
        self.assertEqual(set(self._page_links(self._feed(1, 1))), {"self"})
        feed = self._feed(1, 2, query="Jane Austen")
        self.assertIn("query=Jane+Austen", self._page_links(feed)["next"])


class QueryBuilderTests(unittest.TestCase):
    def test_search_filter_pagination_and_count(self):
        query = Catalog(None).query().search("Shakespeare").lang("en")[2, 10]
        sql = str(query.build(with_count=True))
        self.assertIn("websearch_to_tsquery", sql)
        self.assertIn("tsvec @@", sql)
        self.assertNotIn("to_tsvector", sql)
        self.assertIn("lang_codes @>", sql)
        self.assertIn("SELECT count(*)", sql)
        self.assertNotIn("OVER", sql)
        self.assertIn("AS total_count", sql)
        self.assertIn("LIMIT", sql)
        self.assertIn("OFFSET", sql)
        self.assertEqual((query.page, query.page_size), (2, 10))
        self.assertNotIn("ORDER BY", str(query.build_count()))

        # The fuzzy fallback must stay on the trigram-indexed column.
        fuzzy_sql = str(query.build(fuzzy=True))
        self.assertIn("<%", fuzzy_sql)
        self.assertIn("book_text", fuzzy_sql)

        # Search text is a bound parameter, never part of the SQL text.
        injected = Catalog(None).query().search("love'; DROP TABLE books; --")
        compiled = injected.build().compile()
        self.assertNotIn("DROP TABLE", str(compiled))
        self.assertIn("love'; DROP TABLE books; --", compiled.params.values())

class FeedHandlerTests(unittest.TestCase):
    def setUp(self):
        cherrypy.response.status = 200
        cherrypy.response.headers.clear()

    def test_search_is_live_and_never_cached(self):
        feed, catalog = make_feed()
        feed.search(query="love")
        feed.search(query="love")
        self.assertEqual(catalog.execute.call_count, 2)
        self.assertEqual(cherrypy.response.headers["Surrogate-Control"], "no-store")

    def test_mount_config_caches_feeds_for_a_day_unless_overridden(self):
        headers = dict(OPDS_MOUNT_CONFIG["/opds"]["tools.response_headers.headers"])
        self.assertEqual(headers["Surrogate-Control"], "max-age=86400")
        # Browsers store nothing. Only Fastly caches, through the
        # Surrogate-Control header it strips before responding.
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Pragma", headers)
        # Normal handlers leave the mount header in effect. Only search
        # and error handlers replace it, which other tests cover.
        feed, _catalog = make_feed()
        feed.index()
        self.assertNotIn("Surrogate-Control", cherrypy.response.headers)

    def test_search_timeout_is_a_503(self):
        feed, catalog = make_feed()
        catalog.execute.side_effect = QueryTimeout("late")
        with self.assertRaises(cherrypy.HTTPError) as caught:
            feed.search(query="love")
        self.assertEqual(caught.exception.status, 503)

    def test_error_feeds_are_no_store(self):
        feed, _catalog = make_feed()
        error = feed.bookshelves(category="NOT_A_CATEGORY")
        self.assertEqual(cherrypy.response.status, 404)
        self.assertEqual(error["metadata"]["title"], "Category not found")
        self.assertEqual(cherrypy.response.headers["Surrogate-Control"], "no-store")

        with self.assertRaises(cherrypy.HTTPRedirect):
            feed.bookshelf_groups()

    def test_publication_and_missing_publication(self):
        feed, _catalog = make_feed()
        self.assertEqual(feed.publications(id=1342), _PUBLICATION)
        self.assertEqual(
            cherrypy.response.headers["Content-Type"], OPDS_PUBLICATION_TYPE
        )
        feed, _catalog = make_feed(result_page([]))
        with self.assertRaises(cherrypy.HTTPError) as raised:
            feed.publications(id=999999)
        self.assertEqual(raised.exception.code, 404)

    def test_search_template_advertises_only_query(self):
        feed, _catalog = make_feed()
        link = next(l for l in feed.index()["links"] if l["rel"] == "search")
        self.assertTrue(link["href"].endswith("{?query}"))
        self.assertTrue(link["templated"])

    def test_database_errors_are_not_hidden(self):
        feed, catalog = make_feed()
        catalog.execute.side_effect = RuntimeError("database unavailable")
        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            feed.search(query="love")

    def test_seasonal_shelves_cover_every_month(self):
        self.assertEqual(set(SEASONAL_SHELVES), set(range(1, 13)))
        # The month's core shelf leads its pool.
        self.assertEqual(SEASONAL_SHELVES[12][0][0], 23)  # Christmas in December
        self.assertEqual(SEASONAL_SHELVES[2][0][0], 6)    # Black history in February
        self.assertEqual(SEASONAL_SHELVES[10][0][0], 42)  # Horror in October
        for pool in SEASONAL_SHELVES.values():
            self.assertEqual(len(pool), len({sid for sid, _name in pool}))

    def test_fixed_pages_use_worker_cache_but_book_pages_do_not(self):
        _CACHE.clear()
        feed, catalog = make_feed()
        catalog.get_locc_children.side_effect = (
            lambda code="": [{"code": "BA", "label": "BA: Test"}] if code == "B" else []
        )

        feed.index()
        calls = catalog.execute.call_count
        feed.index()
        self.assertEqual(catalog.execute.call_count, calls)

        feed.bookshelves(category="LITERATURE")
        calls = catalog.bookshelf_counts.call_count
        feed.bookshelves(category="LITERATURE")
        self.assertEqual(catalog.bookshelf_counts.call_count, calls)

        feed.loccs(parent="B")
        calls = catalog.get_locc_children.call_count
        feed.loccs(parent="B")
        self.assertEqual(catalog.get_locc_children.call_count, calls)

        catalog.execute.reset_mock()
        feed.bookshelves(id=68)
        feed.bookshelves(id=68)
        feed.loccs(parent="B", general="1")
        feed.loccs(parent="B", general="1")
        self.assertEqual(catalog.execute.call_count, 4)

    def test_unknown_sorts_fall_back_to_downloads(self):
        for sort in ("nonsense", "random"):
            with self.subTest(sort=sort):
                feed, catalog = make_feed()
                feed.search(query="love", sort=sort)
                sql = str(catalog.execute.call_args.args[0].build())
                self.assertIn("downloads DESC", sql)
                self.assertNotIn("random", sql.lower())

    def test_unfiltered_search_redirects_and_long_input_is_truncated(self):
        feed, catalog = make_feed()
        with self.assertRaises(cherrypy.HTTPRedirect):
            feed.search()
        feed.search(query="x" * 500, locc="y" * 50)
        params = catalog.execute.call_args.args[0].build().compile().params
        self.assertIn("x" * 200, params.values())
        self.assertIn("Y" * 10, params.values())

    def test_sort_only_listing_skips_facets(self):
        feed, catalog = make_feed()
        with patch("opds_catalog.pages.language_label", str):
            feed.search(sort="downloads", sort_order="desc")
        catalog.get_opds_facets.assert_not_called()
        feed.search(query="love")
        catalog.get_opds_facets.assert_called_once()

    def test_facets_only_computed_for_small_result_sets(self):
        feed, catalog = make_feed(result_page(total=20000))
        with patch("opds_catalog.pages.language_label", str):
            feed.search(query="fiction")
        catalog.get_opds_facets.assert_not_called()

        feed, catalog = make_feed(result_page(total=5))
        feed.search(query="love")
        catalog.get_opds_facets.assert_called_once()

    def test_facets_also_need_a_small_unfiltered_scope(self):
        # A facet ignores its own selection, so filtering by French can hide
        # that the language facet would still scan the whole catalog.
        feed, catalog = make_feed(result_page(total=5000))
        catalog.count = Mock(return_value=77764)
        with patch("opds_catalog.pages.language_label", str):
            feed.search(lang="fr")
        catalog.get_opds_facets.assert_not_called()

        feed, catalog = make_feed(result_page(total=5000))
        catalog.count = Mock(return_value=5000)
        with patch("opds_catalog.pages.language_label", str):
            feed.search(lang="fr")
        catalog.get_opds_facets.assert_called_once()


class SchemaValidationTests(unittest.TestCase):
    """Each kind of successful page must be valid against the OPDS schema."""

    def _schema_documents(self):
        """Each exposed handler with the page variants whose schema is checked."""
        feed, catalog = make_feed()
        catalog.get_locc_children.side_effect = lambda parent: (
            [{"code": "B", "label": "Philosophy"}] if parent in ("", "B") else []
        )
        catalog.count.return_value = 1
        return {
            "index": feed.index(),
            "bookshelf navigation": feed.bookshelves(),
            "category navigation": feed.bookshelves(category="LITERATURE"),
            "shelf books": feed.bookshelves(id=68),
            "classification navigation": feed.loccs(),
            "classification children": feed.loccs(parent="B"),
            "classification books": feed.loccs(parent="B", general="1"),
            "subject books": feed.subjects(id=1),
            "publication": feed.publications(id=1342),
            "search": feed.search(query="love"),
        }

    def test_every_page_type_is_valid_opds(self):
        for page_type, document in self._schema_documents().items():
            validator = (
                validate_publication if page_type == "publication" else validate_feed
            )
            with self.subTest(page_type=page_type):
                validator(document)

    def test_empty_results_are_valid_opds(self):
        feed, _catalog = make_feed(result_page([]))
        document = feed.search(query="nothing matches this")
        validate_feed(document)
        self.assertNotIn("publications", document)
        self.assertEqual(document["metadata"]["numberOfItems"], 0)

    def test_cherrypy_error_page_is_valid_opds(self):
        cherrypy.response.headers.clear()
        cherrypy.request.path_info = "/opds/nope"
        document = json.loads(
            _json_error_page("404 Not Found", "No such book.", "", "")
        )
        validate_feed(document)
        self.assertEqual(document["metadata"]["description"], "No such book.")
        self.assertEqual(cherrypy.response.headers["Surrogate-Control"], "no-store")
        self_href = next(l["href"] for l in document["links"] if l["rel"] == "self")
        self.assertTrue(self_href.endswith("/opds/nope"))


class PublicationMappingTests(unittest.TestCase):
    def test_full_publication_matches_the_fixture(self):
        with patch(
            "opds_catalog.publications._locc_label",
            return_value="Language and Literatures",
        ):
            publication = crosswalk_opds(_FIXTURE_ROW)
        if os.environ.get("UPDATE_FIXTURE"):
            write_publication_fixture()
            return
        self.assertEqual(publication, _PUBLICATION)

    def test_unicode_titles_and_authors_survive_the_crosswalk(self):
        row = SimpleNamespace(**vars(_FIXTURE_ROW))
        row.title = "Tytär Δ Café"
        row.creator_names = ["Ångström, Anders"]
        with patch("opds_catalog.publications._locc_label", return_value="X"):
            publication = crosswalk_opds(row)
        self.assertEqual(publication["metadata"]["title"], "Tytär Δ Café")
        self.assertEqual(publication["metadata"]["author"]["name"], "Ångström, Anders")
        json.dumps(publication, ensure_ascii=False)


class RequestBudgetTests(unittest.TestCase):
    def test_connection_restores_the_pool_statement_timeout(self):
        # The pool is shared with the main catalog. A budgeted request
        # lowers statement_timeout on its connection, so the connection
        # must get the pool default back before it is reused.
        conn = MagicMock()
        engine = MagicMock()
        engine.connect.return_value.__enter__.return_value = conn
        with request_budget(5):
            with Catalog(engine)._connection():
                pass
        statements = [str(c.args[0]) for c in conn.execute.call_args_list]
        self.assertTrue(statements[0].startswith("SET statement_timeout = 4"))
        self.assertEqual(statements[-1], "SET statement_timeout = 5000")

    def test_fuzzy_statement_is_capped_at_one_second(self):
        conn = Mock()
        with request_budget(5):
            Catalog(None)._apply_timeout(conn, cap_ms=1000)
        value = int(str(conn.execute.call_args.args[0]).rsplit("=", 1)[-1])
        self.assertGreater(value, 0)
        self.assertLessEqual(value, 1000)


class CacheTests(unittest.TestCase):
    def setUp(self):
        _CACHE.clear()
        cherrypy.response.status = 200

    def test_errors_are_not_cached(self):
        calls = []

        @cached
        def build():
            calls.append(1)
            cherrypy.response.status = 404
            return {"error": True}

        build()
        build()
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
