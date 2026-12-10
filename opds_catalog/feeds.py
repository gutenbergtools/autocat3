"""
feeds.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

Builders for the OPDS 2.0 documents served under /opds: links, navigation
feeds, publication previews, paginated result feeds and facets.

Everything here is a pure function of its arguments. It runs no queries and
never touches CherryPy. OPDS2.py runs the queries and hands over the rows
and request parameters. Constants shared with other modules live in
constants.py.

"""

from dataclasses import dataclass
from datetime import date
from typing import Callable, Dict, List, Optional
from urllib.parse import urlencode

from .constants import (
    COMMON_LANGUAGES,
    MAX_RESULTS,
    OPDS_TYPE,
    SEARCH_TEMPLATE,
    SORT_FACETS,
    Endpoint,
    OrderBy,
)
from .publications import catalog_url

__all__ = [
    "FeedUrls",
    "Listing",
    "book_id",
    "error_feed",
    "facet",
    "facets",
    "feed_links",
    "groups_feed",
    "home_navigation",
    "link",
    "mark_seen",
    "nav",
    "navigation_feed",
    "navigation_group",
    "publications_group",
    "results_feed",
    "rotated",
    "url",
]


@dataclass(frozen=True)
class Listing:
    """How a list of books is requested: page, page size, language and order.

    sort names an OrderBy value and sort_order a SortDirection value. Empty
    strings mean the defaults (downloads, descending).
    """

    page: int
    limit: int
    lang: str = ""
    sort: str = ""
    sort_order: str = ""

    @classmethod
    def from_request(
        cls, page=1, limit=25, lang="", sort="", sort_order=""
    ) -> "Listing":
        """Read the paging params of a request.

        page and limit are clamped to at least 1 and at most 100 items per
        page. Values that are not numbers fall back to 1 and 25.
        """
        try:
            page = max(1, int(page))
        except (TypeError, ValueError):
            page = 1
        try:
            limit = max(1, min(100, int(limit)))
        except (TypeError, ValueError):
            limit = 25
        page = min(page, MAX_RESULTS // limit)
        return cls(
            page,
            limit,
            (lang or "").strip(),
            (sort or "").strip(),
            (sort_order or "").strip(),
        )


# =============================================================================
# Links
# =============================================================================


def url(path: str, params: Optional[Dict] = None) -> str:
    """Build an absolute catalog URL, optionally with query params.

    Params with an empty or None value are left out.
    """
    if params:
        clean = {k: v for k, v in params.items() if v not in ("", None)}
        if clean:
            path = f"{path}?{urlencode(clean, doseq=True)}"
    return catalog_url(path)


def link(rel: str, href: str, **extras) -> Dict:
    """Create a link to an OPDS feed, e.g. the self or start link."""
    return {"rel": rel, "href": url(href), "type": OPDS_TYPE, **extras}


def feed_links(
    self_href: str, up_href: Optional[str], search: bool = True
) -> List[Dict]:
    """The self, start, up (unless None) and search links shared by feeds."""
    links = [link("self", self_href), link("start", Endpoint.ROOT)]
    if up_href is not None:
        links.append(link("up", up_href))
    if search:
        links.append(link("search", SEARCH_TEMPLATE, templated=True))
    return links


def nav(href: str, title: str, count: Optional[int] = None) -> Dict:
    """Create a navigation entry, with an item count when given."""
    item = {"href": url(href), "title": title, "type": OPDS_TYPE, "rel": "subsection"}
    if count:
        item["properties"] = {"numberOfItems": count}
    return item


def facet(href: str, title: str, active: bool, count: Optional[int] = None) -> Dict:
    """Create a facet link. Includes 'rel': 'self' only if active."""
    item = {"href": url(href), "type": OPDS_TYPE, "title": title}
    if active:
        item["rel"] = "self"
    if count is not None:
        item["properties"] = {"numberOfItems": count}
    return item


class FeedUrls:
    """URLs back into one paginated feed: its pages and its facet links.

    base holds the endpoint's identifying query parameters (bookshelf id,
    search text, ...). Page and facet URLs add or override their own
    parameters on top of it, so following a link keeps everything else.
    """

    def __init__(self, endpoint: str, base: Dict):
        self.endpoint = endpoint
        self.base = base

    def page(self, page: int, query: str = "") -> str:
        return url(self.endpoint, {**self.base, "query": query, "page": page})

    def facet(self, query: str, lang: str, sort: str, sort_order: str) -> str:
        """URL of the same feed with another sort order and language filter."""
        return url(
            self.endpoint,
            {
                **self.base,
                "query": query,
                "page": 1,
                "lang": lang,
                "sort": sort,
                "sort_order": sort_order,
            },
        )


# =============================================================================
# Feed documents
# =============================================================================


def home_navigation() -> List[Dict]:
    """A valid fallback collection that links back to the catalog root."""
    return [nav(Endpoint.ROOT, "Project Gutenberg")]


def navigation_feed(
    items: List[Dict], self_href: str, up_href: str, title: str = "Project Gutenberg"
) -> Dict:
    """Feed whose entries are links to other feeds, not publications."""
    return {
        "metadata": {"title": title, "numberOfItems": len(items)},
        "links": feed_links(self_href, up_href),
        # An empty navigation collection is not valid OPDS either. Keep the
        # zero count and provide a way back to the catalog root.
        "navigation": items or home_navigation(),
    }


def navigation_group() -> Dict:
    """Homepage browse entry points: the volunteer shelves and the
    classification tree. "Subjects" would be confused with a book's own
    subject headings, so the classification browse is named for what it is."""
    return {
        "metadata": {"title": "Navigation", "numberOfItems": 2},
        "navigation": [
            nav(Endpoint.BOOKSHELVES, "Browse Reading Lists"),
            nav(Endpoint.LOCCS, "Browse Library Classifications"),
        ],
    }


def groups_feed(
    groups: List[Dict],
    self_href: str,
    up_href: Optional[str],
    number_of_items: Optional[int] = None,
    title: str = "Project Gutenberg",
) -> Dict:
    """Feed made of publication preview groups (the index and category feeds)."""
    metadata = {"title": title}
    if number_of_items is not None:
        metadata["numberOfItems"] = number_of_items
    return {
        "metadata": metadata,
        "links": feed_links(self_href, up_href),
        # A groups collection must also be non-empty. An empty group is valid
        # and accurately represents a category with no publications to show.
        "groups": groups or [
            {"metadata": {"title": title}, "links": [link("self", self_href)]}
        ],
    }


def publications_group(
    title: str, count: int, self_href: str, publications: List[Dict]
) -> Dict:
    """Preview group: a few books and a link to the feed they come from."""
    group = {
        "metadata": {"title": title, "numberOfItems": count},
        "links": [link("self", self_href)],
    }
    if publications:
        group["publications"] = publications
    return group


def results_feed(
    urls: FeedUrls,
    result: Dict,
    up_href: str,
    *,
    title: str = "Project Gutenberg",
    query: str = "",
    facets: Optional[List[Dict]] = None,
    search: bool = True,
) -> Dict:
    """Paginated publications feed with self/up/pagination links.

    result is what Catalog.execute returns: the page of publications plus
    the page number and totals.
    """
    page, total_pages = result["page"], result["total_pages"]
    links = feed_links(urls.page(page, query), up_href, search=search)
    if page > 1:
        links += [
            link("first", urls.page(1, query)),
            link("previous", urls.page(page - 1, query)),
        ]
    if page < total_pages:
        links += [
            link("next", urls.page(page + 1, query)),
            link("last", urls.page(total_pages, query)),
        ]

    feed = {
        "metadata": {
            "title": title,
            "numberOfItems": result["total"],
            "itemsPerPage": result["page_size"],
            "currentPage": page,
        },
        "links": links,
    }
    if result["results"]:
        feed["publications"] = result["results"]
    else:
        # An empty publications array is not valid OPDS. Give empty result
        # pages a navigation collection instead, preserving their metadata.
        feed["navigation"] = home_navigation()
    if facets is not None:
        feed["facets"] = facets
    return feed


def error_feed(
    title: str, detail: str, self_href: str, up_href: str = Endpoint.ROOT
) -> Dict:
    """Feed returned instead of results when a request fails."""
    # OPDS requires at least one non-empty collection, so an error cannot be
    # represented by an empty publications list. Link back to the catalog root.
    return {
        "metadata": {"title": title, "description": detail},
        "links": feed_links(self_href, up_href, search=False),
        "navigation": home_navigation(),
    }


# =============================================================================
# Facets
# =============================================================================


def facets(
    urls: FeedUrls,
    query: str,
    listing: Listing,
    subjects: Optional[List[Dict]],
    languages: Optional[List[Dict]],
    *,
    scope: Optional[Dict] = None,
    subject_id: Optional[int] = None,
    language_label: Callable[[str], str] = str,
) -> List[Dict]:
    """Build the facet groups shared by search and browse feeds.

    subjects and languages are the facet counts for the current result set
    (None when they could not be computed). Without language counts the
    static common-language list is offered instead.

    scope carries the current filters (query, bookshelf_id, locc, ...) so
    that choosing a Top Subject narrows within that scope instead of
    dropping it. language_label gives the display name of a language code.
    """
    default_sort = OrderBy.DOWNLOADS.value
    sort_links = [
        facet(
            urls.facet(query, listing.lang, key, order),
            title,
            (listing.sort or default_sort) == key,
        )
        for key, order, title in SORT_FACETS
        if key != "relevance" or query
    ]
    groups = [{"metadata": {"title": "Sort By"}, "links": sort_links}]

    if subjects:
        groups.append(
            {
                "metadata": {"title": "Top Subjects in Results"},
                "links": subject_links(scope, listing, subjects, subject_id),
            }
        )

    groups.append(
        {
            "metadata": {"title": "Language"},
            "links": language_links(urls, query, listing, languages, language_label),
        }
    )
    return groups


def language_links(
    urls: FeedUrls,
    query: str,
    listing: Listing,
    languages: Optional[List[Dict]],
    language_label: Callable[[str], str],
) -> List[Dict]:
    """Language facet: "Any" plus each language, with counts when known."""
    any_href = urls.facet(query, "", listing.sort, listing.sort_order)
    links = [facet(any_href, "Any", not listing.lang)]
    if languages is None:
        languages = [{"code": code} for code in COMMON_LANGUAGES]
    for item in languages:
        code = item["code"]
        links.append(
            facet(
                urls.facet(query, code, listing.sort, listing.sort_order),
                language_label(code),
                listing.lang == code,
                item.get("count"),
            )
        )
    return links


def subject_links(
    scope: Optional[Dict],
    listing: Listing,
    subjects: List[Dict],
    subject_id: Optional[int],
) -> List[Dict]:
    """Subject facet for search: "Any" clears it, each subject narrows to it."""

    def subject_url(**extra) -> str:
        return url(
            Endpoint.SEARCH,
            {
                **(scope or {}),
                "lang": listing.lang,
                "sort": listing.sort,
                "sort_order": listing.sort_order,
                **extra,
            },
        )

    return [facet(subject_url(), "Any", subject_id is None)] + [
        facet(
            subject_url(subject_id=s["id"]),
            s["name"],
            subject_id == s["id"],
            s["count"],
        )
        for s in subjects
    ]


# =============================================================================
# Publication previews
# =============================================================================


def book_id(pub: Dict) -> Optional[int]:
    """Extract the numeric Gutenberg id from an OPDS publication."""
    try:
        ident = pub["metadata"]["identifier"]
        if isinstance(ident, str) and "/ebooks/" in ident:
            return int(ident.rstrip("/").rsplit("/", 1)[-1])
    except (KeyError, ValueError, AttributeError, TypeError):
        pass
    return None


def mark_seen(seen: set, pubs: List[Dict]) -> None:
    """Record publication ids so later samples skip them."""
    seen.update(bid for bid in map(book_id, pubs) if bid is not None)


def rotated(items: List) -> List:
    """items rotated by the day number, so spotlights change once per day."""
    k = date.today().toordinal() % len(items) if items else 0
    return items[k:] + items[:k]
