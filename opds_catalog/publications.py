"""
publications.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

mv_books_dc row -> OPDS 2.0 publication dicts, plus the text clean-up helpers
they use (based on libgutenberg.DublinCore).

"""

import re
from itertools import zip_longest
from typing import Any, Dict, List, Optional

import cherrypy
from libgutenberg.DublinCore import DublinCore

from .constants import (
    BOOKSHELF_CATEGORY_PREFIX,
    Crosswalk,
    Endpoint,
    OPDS_PUBLICATION_TYPE,
    OPDS_TYPE,
)

# Readium Web Publication Manifest subject schemes
SCHEME_LCC = "http://purl.org/dc/terms/LCC"
SCHEME_GUTENBERG_SUBJECT = "https://www.gutenberg.org/ebooks/subject/"
SCHEME_GUTENBERG_BOOKSHELF = "https://www.gutenberg.org/ebooks/bookshelf/"

_OPDS_ACQUISITION_REL = "http://opds-spec.org/acquisition/open-access"

# PG-generated cover JPEGs. Every book with an epub3.images file also has both
# covers at /cache/epub/{id}/pg{id}.cover.{size}.jpg.
#
# ebookconverter scales each cover to fit inside a box (200x300 for medium,
# 66x100 for small), so the real size varies with the source image's aspect
# ratio and is not stored anywhere. The sizes below are the most common ones,
# measured over a random sample of 400 books: about half of the covers have
# exactly these dimensions and nearly all the rest are smaller in one
# dimension. They are reported anyway because clients need an approximate
# size to reserve space for carousels and book pages before the image loads.
_COVER_SPECS = (
    ("medium", 200, 300, "http://opds-spec.org/image"),
    ("small", 66, 99, "http://opds-spec.org/image/thumbnail"),
)


# =============================================================================
# Text clean-up (MARC subfields, curly quotes, separators)
# =============================================================================

_RE_CURLY_SINGLE = re.compile("[\u2018\u2019]")
_RE_CURLY_DOUBLE = re.compile("[\u201c\u201d]")
_RE_TITLE_SPLITTER = re.compile(r"\s*[;:]\s*")

# Dict keys whose string values get MARC/quote clean-up in crosswalk output.
_FIELDS_TO_FORMAT = frozenset(
    {
        "title",
        "name",  # contributor names
        "publisher",  # MARC 260/264
        "summary",  # MARC 520
        "subject",
        "subjects",
        "bookshelf",
        "bookshelves",
    }
)


def normalize_text(text: str) -> str:
    """Straighten curly quotes, normalize title separators."""
    if not text or not isinstance(text, str):
        return ""
    text = _RE_CURLY_SINGLE.sub("'", text)
    text = _RE_CURLY_DOUBLE.sub('"', text)
    text = _RE_TITLE_SPLITTER.sub(": ", text)
    return text.rstrip(": ").strip()


def format_field(key: str, value: str) -> str:
    if not value or not isinstance(value, str):
        return ""
    if key in _FIELDS_TO_FORMAT:
        value = DublinCore.strip_marc_subfields(value)
        value = normalize_text(value)
    return value.strip()


def format_dict(d: Dict) -> Dict:
    """Recursively format dict values."""
    result = {}
    for key, value in d.items():
        if isinstance(value, str):
            result[key] = format_field(key, value)
        elif isinstance(value, dict):
            result[key] = format_dict(value)
        elif isinstance(value, list):
            result[key] = format_list(key, value)
        else:
            result[key] = value
    return result


def format_list(parent_key: str, lst: List) -> List:
    """Recursively format list items."""
    result = []
    for item in lst:
        if isinstance(item, dict):
            result.append(format_dict(item))
        elif isinstance(item, str):
            result.append(format_field(parent_key, item))
        elif isinstance(item, list):
            result.append(format_list(parent_key, item))
        else:
            result.append(item)
    return result


# =============================================================================
# URLs
# =============================================================================


def _abs_url(base: str, path: str) -> str:
    if not path:
        return ""
    if path.startswith(("http://", "https://")):
        return path
    return f"{base.rstrip('/')}{path if path.startswith('/') else '/' + path}"


def _host_url(config_key: str, path: str) -> str:
    host = cherrypy.config.get(config_key, "www.gutenberg.org")
    base = host if host.startswith(("http://", "https://")) else f"https://{host}"
    return _abs_url(base, path)


def gutenberg_url(path: str) -> str:
    """Absolute URL for files/covers (file_host, usually gutenberg.org)."""
    return _host_url("file_host", path)


def catalog_url(path: str) -> str:
    """Absolute URL for OPDS routes (catalog host from config)."""
    return _host_url("host", path)


def _opds_link(path: str) -> Dict[str, str]:
    """An OPDS link to one of our own routes."""
    return {"href": catalog_url(path), "type": OPDS_TYPE}


# =============================================================================
# Row parsing
# =============================================================================


def _cols(row, *names) -> List[List[Any]]:
    """Array columns as lists (None -> [])."""
    return [list(getattr(row, n)) if getattr(row, n) else [] for n in names]


def _build_creators(row) -> List[Dict[str, Any]]:
    cols = _cols(
        row,
        "creator_names", "creator_roles", "creator_ids",
        "creator_born_floor", "creator_born_ceil",
        "creator_died_floor", "creator_died_ceil",
    )
    return [
        {
            "id": cid,
            "name": name,
            "role": role,
            "born_floor": bf,
            "born_ceil": bc,
            "died_floor": df,
            "died_ceil": dc,
        }
        for name, role, cid, bf, bc, df, dc in zip_longest(*cols, fillvalue=None)
        if name
    ]


def _build_creators_slim(row) -> List[Dict[str, Any]]:
    cols = _cols(row, "creator_names", "creator_roles", "creator_ids")
    return [
        {"id": cid, "name": name, "role": role}
        for name, role, cid in zip_longest(*cols, fillvalue=None)
        if name
    ]


def _build_subjects(row) -> List[Dict[str, Any]]:
    names, ids = _cols(row, "subject_names", "subject_ids")
    return [
        {"id": sid, "subject": name}
        for name, sid in zip_longest(names, ids, fillvalue=None)
        if name
    ]


def _build_bookshelves(row) -> List[Dict[str, Any]]:
    names, ids = _cols(row, "bookshelf_names", "bookshelf_ids")
    return [
        {"id": bid, "bookshelf": name}
        for name, bid in zip_longest(names, ids, fillvalue=None)
        if name
    ]


def _build_formats(row) -> List[Dict[str, Any]]:
    cols = _cols(
        row,
        "format_filenames", "format_filetypes", "format_hr_filetypes",
        "format_mediatypes", "format_extents",
    )
    return [
        {
            "filename": fn,
            "filetype": ftype,
            "hr_filetype": hr,
            "mediatype": med,
            "extent": extent,
        }
        for fn, ftype, hr, med, extent in zip_longest(*cols, fillvalue=None)
        if fn
    ]


# =============================================================================
# OPDS publication pieces
# =============================================================================


def _opds_book_metadata(row) -> Dict[str, Any]:
    languages = list(row.lang_codes or [])
    language = languages[0] if languages and languages[0] else "en"
    return {
        "@type": "http://schema.org/Book",
        "identifier": gutenberg_url(f"/ebooks/{row.book_id}"),
        "title": row.title,
        "language": language,
    }


def _opds_accessibility() -> Dict[str, Any]:
    return {
        "hazard": ["none"],
        "accessMode": ["textual"],
        "accessModeSufficient": [["textual"]],
        "feature": ["displayTransformability", "unlocked"],
    }


# Readium Web Publication Manifest contributor fields.
# creator_roles in mv_books_dc uses full MARC relator labels (e.g. "Author",
# "Illustrator"). Roles without a direct WPM field map to "contributor".
_OPDS_ROLE_FIELDS = {
    "author": "author",
    "creator": "author",
    "dubious author": "author",
    "translator": "translator",
    "editor": "editor",
    "artist": "artist",
    "illustrator": "illustrator",
    "letterer": "letterer",
    "penciler": "penciler",
    "colorist": "colorist",
    "inker": "inker",
}


def _opds_role_field(role: Optional[str]) -> str:
    if not role:
        return "contributor"
    return _OPDS_ROLE_FIELDS.get(role.strip().lower(), "contributor")


def _build_opds_contributor_entry(
    person: Dict[str, Any], *, with_search_link: bool = False
) -> Dict[str, Any]:
    contributor = {"name": person["name"], "sortAs": person["name"]}
    if with_search_link and person.get("id"):
        contributor["identifier"] = gutenberg_url(f"/ebooks/author/{person['id']}")
        contributor["links"] = [
            _opds_link(f"{Endpoint.SEARCH}?author_id={person['id']}")
        ]
    return contributor


def _set_publication_contributors(
    publication_metadata: Dict[str, Any],
    creators: List[Dict[str, Any]],
    *,
    with_search_link: bool = False,
) -> None:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for person in creators:
        if not person.get("name"):
            continue
        field = _opds_role_field(person.get("role"))
        grouped.setdefault(field, []).append(
            _build_opds_contributor_entry(person, with_search_link=with_search_link)
        )

    for field, entries in grouped.items():
        publication_metadata[field] = entries[0] if len(entries) == 1 else entries


def _opds_description(row) -> Optional[str]:
    """The catalog summary (MARC 520), or None when the book has none.

    A description holds prose about the book only. Creators, reading level,
    rights and download counts are metadata, not descriptions, so they are
    not mixed in here.
    """
    summary = list(row.summary or [])
    description = summary[0] if summary else None
    return description or None


def _opds_subject(
    name: str, scheme: str, code: str, path: str, **extra
) -> Dict[str, Any]:
    """A Readium subject entry linking to its browse feed."""
    return {
        "name": name,
        "scheme": scheme,
        "code": code,
        "links": [_opds_link(path)],
        **extra,
    }


def _opds_bookshelf_subject_metadata(
    bookshelves: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    subject_objs = []
    for b in bookshelves:
        name = b.get("bookshelf")
        shelf_id = b.get("id")
        if not name or shelf_id is None:
            continue
        subject_objs.append(
            _opds_subject(
                name.removeprefix(BOOKSHELF_CATEGORY_PREFIX),
                SCHEME_GUTENBERG_BOOKSHELF,
                str(shelf_id),
                f"{Endpoint.BOOKSHELVES}?id={shelf_id}",
            )
        )
    return subject_objs


def _locc_label(code: str) -> str:
    """LoCC name from the catalog loccs table (catalog.locname)."""
    if not code:
        return ""
    try:
        from catalog import locname

        label = locname(code)
    except Exception:
        return ""
    if not label or label == "Not a valid Classification":
        return ""
    return label


def _opds_subject_metadata(
    raw_subjects: List[Dict[str, Any]], locc_codes: List[str]
) -> List[Dict[str, Any]]:
    subject_objs = []
    for s in raw_subjects:
        if not s.get("subject"):
            continue
        if s.get("id") is not None:
            subject_objs.append(
                _opds_subject(
                    s["subject"],
                    SCHEME_GUTENBERG_SUBJECT,
                    str(s["id"]),
                    f"{Endpoint.SUBJECTS}?id={s['id']}",
                )
            )
        else:
            subject_objs.append({"name": s["subject"]})
    for code in locc_codes:
        main_class = code[0].upper() if code else ""
        label = _locc_label(main_class)
        name = f"{label}: {code}" if label else code
        subject_objs.append(
            _opds_subject(
                name,
                SCHEME_LCC,
                code,
                f"{Endpoint.SEARCH}?locc={code}",
                sortAs=code,
            )
        )
    return subject_objs


def _opds_self_link(book_id) -> Dict[str, str]:
    return {
        "rel": "self",
        "href": catalog_url(f"{Endpoint.PUBLICATIONS}?id={book_id}"),
        "type": OPDS_PUBLICATION_TYPE,
    }


def _opds_acquisition_links(
    formats: List[Dict[str, Any]], book_id
) -> List[Dict[str, Any]]:
    """First materialized file (epub3.images only), else the book page."""
    for f in formats:
        fn = f.get("filename")
        if not fn:
            continue
        mtype = (f.get("mediatype") or "").strip()
        link = {
            "rel": _OPDS_ACQUISITION_REL,
            "href": gutenberg_url(fn),
            "type": mtype or "application/epub+zip",
        }
        if f.get("extent") is not None and f["extent"] > 0:
            link["length"] = f["extent"]
        if f.get("hr_filetype"):
            link["title"] = f["hr_filetype"]
        return [link]
    return [{
        "rel": _OPDS_ACQUISITION_REL,
        "href": gutenberg_url(f"/ebooks/{book_id}"),
        "type": "text/html",
    }]


def _opds_cover_images(book_id, formats: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cover links for books that have a generated epub (and therefore covers)."""
    if not formats:
        return []
    return [
        {
            "href": gutenberg_url(
                f"/cache/epub/{book_id}/pg{book_id}.cover.{size}.jpg"
            ),
            "type": "image/jpeg",
            "width": width,
            "height": height,
            "rel": rel,
        }
        for size, width, height, rel in _COVER_SPECS
    ]


def _opds_publication(
    publication_metadata: Dict[str, Any],
    formats: List[Dict[str, Any]],
    book_id,
) -> Dict[str, Any]:
    """Assemble a publication and apply the shared text clean-up."""
    links = [_opds_self_link(book_id)]
    links.extend(_opds_acquisition_links(formats, book_id))

    result = {"metadata": publication_metadata, "links": links}
    images = _opds_cover_images(book_id, formats)
    if images:
        result["images"] = images
    return format_dict(result)


# =============================================================================
# Crosswalks
# =============================================================================


def crosswalk_opds_small(row) -> Dict[str, Any]:
    """Compact OPDS publication for catalog/search/browse lists."""
    publication_metadata = _opds_book_metadata(row)
    _set_publication_contributors(publication_metadata, _build_creators_slim(row))

    formats = _build_formats(row)
    return _opds_publication(publication_metadata, formats, row.book_id)


def crosswalk_opds(row) -> Dict[str, Any]:
    """Full OPDS publication for /opds/publications detail."""
    creators = _build_creators(row)
    formats = _build_formats(row)
    locc_codes = [code for code in (row.locc_codes or []) if code]

    publication_metadata = _opds_book_metadata(row)
    publication_metadata["accessibility"] = _opds_accessibility()
    _set_publication_contributors(publication_metadata, creators, with_search_link=True)

    if row.release_date:
        publication_metadata["published"] = row.release_date

    description = _opds_description(row)
    if description:
        publication_metadata["description"] = description

    subject_objs = (
        _opds_bookshelf_subject_metadata(_build_bookshelves(row))
        + _opds_subject_metadata(_build_subjects(row), locc_codes)
    )
    if subject_objs:
        publication_metadata["subject"] = subject_objs

    if row.publisher:
        publication_metadata["publisher"] = row.publisher

    return _opds_publication(publication_metadata, formats, row.book_id)


CROSSWALK_MAP = {
    Crosswalk.OPDS: crosswalk_opds,
    Crosswalk.OPDS_SMALL: crosswalk_opds_small,
}
