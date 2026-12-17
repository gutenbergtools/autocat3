"""
request_helpers.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

Small helpers for reading OPDS request parameters.

"""

from typing import Optional

from libgutenberg import GutenbergGlobals as gg

from .constants import SortDirection

_LANGUAGE_MAP = gg.language_map()
_SORT_DIRECTIONS = {"asc": SortDirection.ASC, "desc": SortDirection.DESC}


def language_label(code: str) -> str:
    """Return the catalog's language name, or the name from language_map."""
    from catalog import langname

    label = langname(code)
    if label and label != "Not a valid language":
        return label
    return _LANGUAGE_MAP.get(code, code) or code


def flag(value) -> bool:
    """Read a true/false query parameter. Anything else is false."""
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def optional_int(value) -> Optional[int]:
    """Parse an optional integer query parameter. Junk counts as absent."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def sort_direction(order: str) -> Optional[SortDirection]:
    """Read the optional sort direction."""
    return _SORT_DIRECTIONS.get(order)


def search_scope(
    q,
    query: str,
    locc: str,
    author_id: Optional[int],
    bookshelf_id: Optional[int],
):
    """Apply the filters accepted by /opds/search, except lang and subject."""
    if query.strip():
        q.search(query)
    if locc:
        q.locc(locc)
    if author_id is not None:
        q.author_id(author_id)
    if bookshelf_id is not None:
        q.bookshelf_id(bookshelf_id)
    return q
