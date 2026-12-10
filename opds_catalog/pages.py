"""
pages.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

Database-backed assembly of OPDS feeds.

The CherryPy routes and response cache live in OPDS2.py. This module builds
individual catalog pages and owns their database queries. Unexpected database
errors are allowed to propagate: the mounted OPDS error handler turns them into
a JSON 500 response. Empty results and invalid user input are handled explicitly
where they occur.

"""

from typing import Callable, Dict, List, Optional

import cherrypy

from . import feeds
from .database import Catalog, QueryTimeout, request_budget
from .constants import (
    SAMPLE_LIMIT,
    Crosswalk,
    CuratedBookshelves,
    Endpoint,
    OrderBy,
    SortDirection,
)
from .feeds import Listing
from .request_helpers import language_label, sort_direction

OPDS = Crosswalk.OPDS
OPDS_SMALL = Crosswalk.OPDS_SMALL
VALID_SORTS = {order.value for order in OrderBy}


class PageBuilder:
    """Queries and page builders shared by the OPDS route handlers."""

    def __init__(self):
        self._catalog = None

    @property
    def catalog(self):
        if self._catalog is None:
            self._catalog = Catalog(cherrypy.engine.pool.engine)
        return self._catalog

    def _query(self, crosswalk=OPDS):
        return self.catalog.query(crosswalk)

    def _execute(
        self,
        scope: Callable,
        listing: Listing,
        *,
        subject_id: Optional[int] = None,
        crosswalk: Crosswalk = OPDS_SMALL,
    ) -> Dict:
        """Fetch one page of books with the requested filters and ordering."""
        q = scope(self._query(crosswalk))
        if listing.lang:
            q.lang(listing.lang)
        if subject_id is not None:
            q.subject_id(subject_id)
        if listing.sort in VALID_SORTS:
            q.order_by(OrderBy(listing.sort), sort_direction(listing.sort_order))
        else:
            q.order_by(OrderBy.DOWNLOADS)
        return self.catalog.execute(q[listing.page, listing.limit])

    def _shelf_sample(self, shelf_id: int, seen: set, with_count: bool) -> Dict:
        """Return popular books from a shelf, excluding books already shown."""
        q = self._query(OPDS_SMALL).bookshelf_id(shelf_id)
        if seen:
            q.where("book_id <> ALL(:seen_ids)", seen_ids=list(seen))
        result = self.catalog.execute(
            q.order_by(OrderBy.DOWNLOADS)[1, SAMPLE_LIMIT], with_count=with_count
        )
        feeds.mark_seen(seen, result.get("results", []))
        return result

    def _category_count(self, cat: CuratedBookshelves) -> int:
        """Count distinct books across all shelves in a category."""
        q = self._query().where(
            "EXISTS (SELECT 1 FROM mn_books_bookshelves mbb "
            "WHERE mbb.fk_books = book_id "
            "AND mbb.fk_bookshelves = ANY(:shelf_ids))",
            shelf_ids=[sid for sid, _ in cat.shelves],
        )
        return self.catalog.count(q)

    def _books_on_class(self, code: str) -> int:
        """Count books filed directly on a top-level LoCC class."""
        if len(code) != 1:
            return 0
        return self.catalog.count(self._query().locc(code))

    def _locc_nav_item_count(self, code: str) -> int:
        """Count the entries that a classification code's page will list."""
        children = self.catalog.get_locc_children(code)
        if children:
            return len(children) + (1 if self._books_on_class(code) else 0)
        return self.catalog.count(self._query().locc(code))

    def _browse(
        self,
        endpoint: str,
        key: Dict,
        scope: Callable,
        up_href: str,
        listing: Listing,
        *,
        query: str = "",
        facet_scope: Optional[Dict] = None,
        subject_id: Optional[int] = None,
        include_subjects: bool = True,
        crosswalk: Crosswalk = OPDS_SMALL,
    ) -> Dict:
        """Build a book feed for search or one shelf, LoCC leaf or subject."""
        try:
            with request_budget():
                result = self._execute(
                    scope, listing, subject_id=subject_id, crosswalk=crosswalk
                )
                urls = feeds.FeedUrls(
                    endpoint,
                    {
                        **key,
                        "limit": listing.limit,
                        "lang": listing.lang,
                        "sort": listing.sort,
                        "sort_order": listing.sort_order,
                    },
                )
                facet_counts = self.catalog.get_opds_facets(
                    scope,
                    lang=listing.lang,
                    subject_id=subject_id,
                    include_subjects=include_subjects,
                )
                return feeds.results_feed(
                    urls,
                    result,
                    up_href,
                    query=query,
                    facets=feeds.facets(
                        urls,
                        query,
                        listing,
                        facet_counts["subjects"],
                        facet_counts["languages"],
                        scope=facet_scope,
                        subject_id=subject_id,
                        language_label=language_label,
                    ),
                )
        except QueryTimeout:
            raise cherrypy.HTTPError(503, "The catalog did not answer in time.")

    def _build_index(self) -> Dict:
        """Build the root feed with popular and recently added publications."""
        seen = set()

        def top_group(title: str, order: OrderBy):
            result = self.catalog.execute(
                self._query(OPDS_SMALL).order_by(order, SortDirection.DESC)[
                    1, SAMPLE_LIMIT
                ]
            )
            feeds.mark_seen(seen, result["results"])
            if result["results"]:
                return feeds.publications_group(
                    title,
                    result["total"],
                    f"{Endpoint.SEARCH}?sort={order.value}&sort_order=desc",
                    result["results"],
                )

        def category_group(cat: CuratedBookshelves):
            shelves = feeds.rotated(cat.shelves)
            for shelf_id, _shelf_name in shelves:
                result = self._shelf_sample(shelf_id, seen, with_count=False)
                if result["results"]:
                    return feeds.publications_group(
                        cat.genre,
                        self._category_count(cat),
                        f"{Endpoint.BOOKSHELF_GROUPS}?category={cat.name}",
                        result["results"],
                    )

        groups = [feeds.navigation_group()]
        for title, order in (
            ("Recently Added", OrderBy.RELEASE_DATE),
            ("Most Popular", OrderBy.DOWNLOADS),
        ):
            group = top_group(title, order)
            if group:
                groups.append(group)
        for cat in CuratedBookshelves.homepage_order():
            group = category_group(cat)
            if group:
                groups.append(group)

        return feeds.groups_feed(groups, Endpoint.ROOT, up_href=None)

    def _build_bookshelf_navigation(self) -> Dict:
        """List all curated bookshelf categories."""
        items = [
            feeds.nav(
                f"{Endpoint.BOOKSHELVES}?category={cat.name}",
                cat.genre,
                len(cat.shelf_names),
            )
            for cat in sorted(CuratedBookshelves, key=lambda cat: cat.genre)
        ]
        return feeds.navigation_feed(items, Endpoint.BOOKSHELVES, Endpoint.ROOT)

    def _build_bookshelf_category_navigation(
        self, cat: CuratedBookshelves
    ) -> Dict:
        """List the shelves in one category, alphabetically."""
        shelves = sorted(cat.shelves, key=lambda shelf: shelf[1])
        counts = self.catalog.bookshelf_counts([sid for sid, _ in shelves])
        items = [
            feeds.nav(f"{Endpoint.BOOKSHELVES}?id={sid}", name, counts.get(sid))
            for sid, name in shelves
        ]
        return feeds.navigation_feed(
            items,
            f"{Endpoint.BOOKSHELVES}?category={cat.name}",
            Endpoint.BOOKSHELVES,
            title=cat.genre,
        )

    def _build_bookshelf_groups(self, cat: CuratedBookshelves) -> Dict:
        """List a category's shelves with a sample from each."""
        seen = set()
        shelves = cat.shelves
        counts = self.catalog.bookshelf_counts([sid for sid, _ in shelves])
        groups = []
        for sid, name in feeds.rotated(shelves):
            result = self._shelf_sample(sid, seen, with_count=False)
            if result["results"]:
                groups.append(
                    feeds.publications_group(
                        name,
                        counts.get(sid, 0),
                        f"{Endpoint.BOOKSHELVES}?id={sid}",
                        result["results"],
                    )
                )

        return feeds.groups_feed(
            groups,
            f"{Endpoint.BOOKSHELF_GROUPS}?category={cat.name}",
            Endpoint.ROOT,
            number_of_items=len(cat.shelf_names),
            title=cat.genre,
        )

    def _build_locc_navigation(self, parent: str, children: List) -> Dict:
        """List the codes below one Library of Congress class."""
        items = []
        general = self._books_on_class(parent)
        if general:
            caption = self.catalog.get_locc_label(parent) or parent
            items.append(
                feeds.nav(
                    f"{Endpoint.LOCCS}?parent={parent}&general=1",
                    f"{caption} (General)",
                    general,
                )
            )
        for child in children:
            code = child["code"]
            label = child.get("label") or code
            if parent:
                _, sep, rest = label.partition(":")
                if sep:
                    label = rest.strip()
            count = self._locc_nav_item_count(code)
            if count:
                items.append(feeds.nav(f"{Endpoint.LOCCS}?parent={code}", label, count))

        return feeds.navigation_feed(
            items,
            f"{Endpoint.LOCCS}?parent={parent}" if parent else Endpoint.LOCCS,
            Endpoint.LOCCS if parent else Endpoint.ROOT,
        )
