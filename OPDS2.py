"""
OPDS2.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

OPDS 2.0 JSON feeds for the Project Gutenberg catalog.

This module contains the CherryPy routes mounted at /opds and their HTTP
configuration. Database queries and feed assembly live in opds_catalog.pages.
Request parsing lives in opds_catalog.request_helpers. Unexpected failures are
handled by the JSON error page configured below, not converted into empty feeds.

"""

import json
from functools import wraps
from http import HTTPStatus
from typing import Callable, Dict, Optional

import cherrypy
from repoze.lru import ExpiringLRUCache

from opds_catalog import feeds
from opds_catalog.constants import (
    MAX_LOCC_LENGTH,
    MAX_QUERY_LENGTH,
    OPDS_PUBLICATION_TYPE,
    OPDS_TYPE,
    CuratedBookshelves,
    Endpoint,
    OrderBy,
)
from opds_catalog.feeds import Listing
from opds_catalog.request_helpers import flag, optional_int, search_scope
from opds_catalog.pages import OPDS, OPDS_SMALL, PageBuilder


def _no_store() -> None:
    """Tell Fastly and browsers not to cache this response."""
    cherrypy.response.headers["Surrogate-Control"] = "no-store"
    cherrypy.response.headers["Cache-Control"] = "no-store"


def _json_error_page(status, message, traceback, version):
    """Return errors as OPDS documents so catalog clients can parse them."""
    cherrypy.response.status = status
    cherrypy.response.headers["Content-Type"] = OPDS_TYPE
    _no_store()
    return json.dumps(
        feeds.error_feed(status, message, cherrypy.request.path_info)
    )


OPDS_MOUNT_CONFIG = {
    "/opds": {
        "tools.response_headers.on": True,
        "tools.json_in.on": True,
        "tools.json_out.on": True,
        # json_out sets Content-Type last, so set the OPDS type here.
        "tools.json_out.content_type": OPDS_TYPE,
        "tools.I18nTool.on": False,
        "tools.sessions.on": False,
        # The global expires tool would overwrite the no-store headers that
        # search and error handlers set, so /opds sets its own headers.
        "tools.expires.on": False,
        "error_page.404": _json_error_page,
        "error_page.500": _json_error_page,
        "error_page.default": _json_error_page,
        "tools.response_headers.headers": [
            ("Access-Control-Allow-Origin", "*"),
            ("Access-Control-Allow-Methods", "GET"),
            ("Access-Control-Allow-Headers", "Accept, Content-Type"),
            # Fastly reads Surrogate-Control and strips it before the client,
            # so the edge can cache while browsers store nothing.
            # _no_store() also sets Surrogate-Control to no-store.
            ("Cache-Control", "no-store"),
            ("Surrogate-Control", "max-age=86400"),
        ],
    }
}


_CACHE = ExpiringLRUCache(256, default_timeout=24 * 60 * 60)


def cached(func):
    """Memoize a page in process memory for a day, shared by all threads."""

    @wraps(func)
    def wrapper(*args, **kwargs):
        key = (func.__name__, args, tuple(sorted(kwargs.items())))
        page = _CACHE.get(key)
        if page is None:
            page = func(*args, **kwargs)
            if page is not None and not str(cherrypy.response.status).startswith(("4", "5")):
                _CACHE.put(key, page)
        return page

    return wrapper


class OPDSFeed(PageBuilder):
    """HTTP handlers and request-level error handling."""

    # Only fixed pages with few variants go in the worker cache:
    # navigation, the index, and the bookshelf groups (one page per
    # category). Shelf, LoCC, subject and search book pages have too many
    # parameter variants to be worth the memory, so Fastly caches those.
    @cached
    def _bookshelf_navigation(self):
        """Cached list of bookshelf categories."""
        return self._build_bookshelf_navigation()

    @cached
    def _bookshelf_category_navigation(self, cat: CuratedBookshelves):
        """Cached list of the shelves in one category."""
        return self._build_bookshelf_category_navigation(cat)

    @cached
    def _locc_navigation(self, parent: str):
        """Cached LoCC codes below parent, or None if parent has none."""
        children = self.catalog.get_locc_children(parent)
        if children:
            return self._build_locc_navigation(parent, children)

    def _error_feed(
        self,
        title: str,
        detail: str,
        self_href: str,
        up_href: str = Endpoint.ROOT,
        status: HTTPStatus = HTTPStatus.INTERNAL_SERVER_ERROR,
    ) -> Dict:
        """Return an OPDS error document for an invalid request."""
        cherrypy.response.status = status
        _no_store()
        return feeds.error_feed(title, detail, self_href, up_href)

    def _category_feed(
        self,
        category: str,
        self_href: str,
        up_href: str,
        build: Callable[[CuratedBookshelves], Dict],
    ) -> Dict:
        """Build a category feed, or report an unknown category."""
        cat = CuratedBookshelves.named(category)
        if cat is None:
            return self._error_feed(
                "Category not found",
                f"Bookshelf category {category} was not found.",
                self_href,
                up_href,
                status=HTTPStatus.NOT_FOUND,
            )
        return build(cat)

    @cherrypy.expose
    @cached
    def index(self, **_):
        """Root catalog."""
        return self._build_index()

    @cherrypy.expose
    def bookshelves(
        self,
        id: Optional[int] = None,
        category: Optional[str] = None,
        page: int = 1,
        limit: int = 25,
        lang: str = "",
        sort: str = "",
        sort_order: str = "",
        **_,
    ):
        """List categories, the shelves in a category, or one shelf's books."""
        listing = Listing.from_request(page, limit, lang, sort, sort_order)

        if id is not None:
            parent_cat = CuratedBookshelves.for_shelf(id)
            parent = parent_cat.name if parent_cat else None
            up_href = (
                f"{Endpoint.BOOKSHELVES}?category={parent}"
                if parent
                else Endpoint.BOOKSHELVES
            )
            return self._browse(
                Endpoint.BOOKSHELVES,
                {"id": id},
                lambda q: q.bookshelf_id(id),
                up_href,
                listing,
                facet_scope={"bookshelf_id": id},
            )

        if category is not None:
            return self._category_feed(
                category,
                f"{Endpoint.BOOKSHELVES}?category={category}",
                Endpoint.BOOKSHELVES,
                self._bookshelf_category_navigation,
            )

        return self._bookshelf_navigation()

    @cherrypy.expose
    @cached
    def bookshelf_groups(self, category: Optional[str] = None, **_):
        """List a category's shelves with publication previews."""
        if category is None:
            return self._error_feed(
                "Category required",
                "A bookshelf category is required.",
                Endpoint.BOOKSHELF_GROUPS,
                status=HTTPStatus.BAD_REQUEST,
            )
        return self._category_feed(
            category,
            f"{Endpoint.BOOKSHELF_GROUPS}?category={category}",
            Endpoint.ROOT,
            self._build_bookshelf_groups,
        )

    @cherrypy.expose
    def loccs(
        self,
        parent: str = "",
        general: str = "",
        page: int = 1,
        limit: int = 25,
        lang: str = "",
        sort: str = "",
        sort_order: str = "",
        **_,
    ):
        """Browse Library of Congress classes or the books on one code.

        Books filed directly on a class are reached with general=1 because
        the class page itself lists the codes beneath it.
        """
        parent = (parent or "").strip().upper()
        general = flag(general)
        listing = Listing.from_request(page, limit, lang, sort, sort_order)
        if not general:
            navigation = self._locc_navigation(parent)
            if navigation is not None:
                return navigation

        return self._browse(
            Endpoint.LOCCS,
            {"parent": parent, "general": "1" if general else ""},
            lambda q: q.locc(parent),
            Endpoint.LOCCS,
            listing,
            facet_scope={"locc": parent},
        )

    @cherrypy.expose
    def subjects(
        self,
        id: int,
        page: int = 1,
        limit: int = 25,
        lang: str = "",
        sort: str = "",
        sort_order: str = "",
        **_,
    ):
        """List the books in one subject."""
        listing = Listing.from_request(page, limit, lang, sort, sort_order)
        return self._browse(
            Endpoint.SUBJECTS,
            {"id": id},
            lambda q: q.subject_id(id),
            Endpoint.SUBJECTS,
            listing,
            include_subjects=False,
        )

    @cherrypy.expose
    def publications(self, id: int, **_):
        """Return one publication by Gutenberg ebook number."""
        result = self.catalog.execute(self._query(OPDS).etext(id)[1, 1])
        if not result["results"]:
            raise cherrypy.HTTPError(404, "No ebook by that number.")

        cherrypy.response.headers["Content-Type"] = OPDS_PUBLICATION_TYPE
        return result["results"][0]

    @cherrypy.expose
    def search(
        self,
        query: str = "",
        page: int = 1,
        limit: int = 25,
        lang: str = "",
        sort: str = "",
        sort_order: str = "",
        locc: str = "",
        author_id: Optional[int] = None,
        subject_id: Optional[int] = None,
        bookshelf_id: Optional[int] = None,
        modified_since: str = "",
        **_,
    ):
        """Search the catalog, with optional filters, facets and pagination."""
        # Search results are never cached: neither here nor at Fastly.
        _no_store()
        listing = Listing.from_request(page, limit, lang, sort, sort_order)
        subject_id = optional_int(subject_id)
        author_id = optional_int(author_id)
        bookshelf_id = optional_int(bookshelf_id)
        query = (query or "").strip()[:MAX_QUERY_LENGTH]
        locc = (locc or "").strip()[:MAX_LOCC_LENGTH]
        modified_since = (modified_since or "").strip()

        # An empty search is a full catalog scan with facets. Send it to the
        # cached root feed instead.
        if not (
            query
            or locc
            or listing.lang
            or modified_since
            or author_id is not None
            or subject_id is not None
            or bookshelf_id is not None
        ):
            raise cherrypy.HTTPRedirect(Endpoint.ROOT, status=HTTPStatus.FOUND)

        def scope(q):
            search_scope(q, query, locc, author_id, bookshelf_id)
            if modified_since:
                q.modified_after(modified_since)
            return q

        # The filemtime feed is intended for mirrors, so include full metadata.
        crosswalk = OPDS if listing.sort == OrderBy.FILEMTIME.value else OPDS_SMALL
        return self._browse(
            Endpoint.SEARCH,
            {
                "limit": listing.limit,
                "lang": listing.lang,
                "sort": listing.sort,
                "sort_order": listing.sort_order,
                "locc": locc,
                "author_id": author_id,
                "subject_id": subject_id,
                "bookshelf_id": bookshelf_id,
                "modified_since": modified_since,
            },
            scope,
            Endpoint.ROOT,
            listing,
            query=query,
            # subject_id is supplied by the facet itself, so not in this scope.
            facet_scope={
                "query": query,
                "locc": locc,
                "author_id": author_id,
                "bookshelf_id": bookshelf_id,
                "modified_since": modified_since,
            },
            subject_id=subject_id,
            crosswalk=crosswalk,
        )


if __name__ == "__main__":
    import os

    from cherrypy.process import plugins
    from libgutenberg import GutenbergDatabase

    import ConnectionPool  # noqa: F401  registers plugins.ConnectionPool

    _local_conf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test.conf")
    if os.path.exists(_local_conf):
        cherrypy.config.update(_local_conf)
    cherrypy.config.update(
        {"server.socket_host": "0.0.0.0", "server.socket_port": 8080}
    )

    GutenbergDatabase.options.update(cherrypy.config)
    cherrypy.engine.pool = plugins.ConnectionPool(
        cherrypy.engine,
        params=GutenbergDatabase.get_connection_params(cherrypy.config),
    )
    cherrypy.engine.pool.subscribe()

    @cherrypy.tools.register("before_finalize")
    def cors():
        cherrypy.response.headers["Access-Control-Allow-Origin"] = "*"
        cherrypy.response.headers["Access-Control-Allow-Methods"] = "GET, OPTIONS"
        cherrypy.response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Accept"
        )
        cherrypy.response.headers["Access-Control-Max-Age"] = "86400"
        if cherrypy.request.method == "OPTIONS":
            cherrypy.response.status = 200
            cherrypy.response.body = b""
            cherrypy.request.handler = None

    cherrypy.tree.mount(OPDSFeed(), "/opds", {"/": OPDS_MOUNT_CONFIG["/opds"]})
    try:
        cherrypy.engine.start()
        cherrypy.engine.block()
    except KeyboardInterrupt:
        cherrypy.engine.exit()
