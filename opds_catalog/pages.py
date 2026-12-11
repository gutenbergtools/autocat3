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

from datetime import date
from typing import Callable, Dict, List, Optional

import cherrypy

from . import feeds
from .database import Catalog, QueryTimeout, request_budget
from .constants import (
    MAX_RESULTS,
    SAMPLE_LIMIT,
    SEASONAL_SHELVES,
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
        with_facets: bool = True,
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
                # Facet counts scan the whole result set. Only compute them
                # inside the browsable window, where the cost is bounded
                # and the counts are useful for narrowing. Above it, the
                # feed still gets sort links and the static language list.
                facet_scope_is_small = (
                    with_facets
                    and result["total"] is not None
                    and result["total"] <= MAX_RESULTS
                )
                # A facet ignores its own selection, so a filtered result
                # can still hide a huge scope. Check the unfiltered scope
                # too when a filter is active. Every facet only adds
                # filters to it, so this bounds all of them.
                if facet_scope_is_small and (listing.lang or subject_id is not None):
                    facet_scope_is_small = (
                        self.catalog.count(scope(self._query())) <= MAX_RESULTS
                    )
                if facet_scope_is_small:
                    facet_counts = self.catalog.get_opds_facets(
                        scope,
                        lang=listing.lang,
                        subject_id=subject_id,
                        include_subjects=include_subjects,
                    )
                else:
                    facet_counts = {"subjects": None, "languages": None}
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

        def top_group(title: str, order: OrderBy):
            result = self.catalog.execute(
                self._query(OPDS_SMALL).order_by(order, SortDirection.DESC)[
                    1, SAMPLE_LIMIT
                ]
            )
            if result["results"]:
                return feeds.publications_group(
                    title,
                    result["total"],
                    f"{Endpoint.SEARCH}?sort={order.value}&sort_order=desc",
                    result["results"],
                )

        def featured_group(shelf_id: int, name: str):
            result = self.catalog.execute(
                self._query(OPDS_SMALL)
                .bookshelf_id(shelf_id)
                .order_by(OrderBy.DOWNLOADS)[1, SAMPLE_LIMIT]
            )
            if result["results"]:
                return feeds.publications_group(
                    f"Seasonal: {name}",
                    result["total"],
                    f"{Endpoint.BOOKSHELVES}?id={shelf_id}",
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
        seasonal = list(SEASONAL_SHELVES[date.today().month])
        # The first shelf is the month's core and always leads. The second
        # slot rotates through the rest so the page still changes daily.
        for shelf_id, name in (seasonal[:1] + feeds.rotated(seasonal[1:]))[:2]:
            group = featured_group(shelf_id, name)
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
