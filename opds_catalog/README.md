# OPDS 2.0 catalog

This package builds the OPDS 2.0 JSON feeds served under `/opds`.

The web routes, HTTP headers, response cache and error page are in
[`../OPDS2.py`](../OPDS2.py). This package handles the layers below HTTP:
database queries, conversion of rows to publications, and feed documents.

## Files

| File | What it does |
| --- | --- |
| `database.py` | Builds and runs queries. `CatalogQuery` builds a query, `Catalog` runs it. |
| `publications.py` | Converts one `mv_books_dc` row into an OPDS publication. `crosswalk_opds` builds the full record and `crosswalk_opds_small` the list version. |
| `feeds.py` | Builds feed documents. It does not use the database or CherryPy. |
| `pages.py` | Connects queries and feed builders for each route. |
| `request_helpers.py` | Reads request parameters and search filters. |
| `constants.py` | Endpoints, sort and search options, curated bookshelves. |
| `validation.py` | Checks documents against the OPDS schemas in tests. |
| `test_feeds.py` | Tests and fixture commands. |
| `publication.fixture.json` | Saved expected publication for book 1342. |

## Running

Run the tests:

```bash
.venv/bin/python -m unittest opds_catalog.test_feeds -v
```

The tests do not need PostgreSQL. They replace the database with a fake
catalog and check the output against the official OPDS schemas. The first run
downloads those schemas, so it needs network access.

Run a local server on port 8080:

```bash
.venv/bin/python OPDS2.py
```

It reads `test.conf` if the file exists.

Check response headers:

```bash
# A normal feed should send Surrogate-Control: max-age=86400
curl -i http://localhost:8080/opds/

# Search should send Surrogate-Control: no-store
curl -i 'http://localhost:8080/opds/search?query=love'
```

The logs are `error.log` and `access.log`. A database error is returned as an
OPDS error document, so check `error.log` when a feed fails.

## Common tasks

### Add an endpoint

1. Add the path to `Endpoint` in `constants.py`.
2. Add query code to `database.py` if the page needs new data.
3. Build the page in `pages.py`.
4. Add the CherryPy handler in `OPDS2.py`.
5. Decide how the page is cached. Add `@cached` only for navigation pages
   and single fixed pages like the index and bookshelf groups. Book pages
   are cached by Fastly, and `_no_store()` turns caching off entirely. See
   [Caching and headers](#caching-and-headers).
6. Add a test. For a feed page, also add it to `SchemaValidationTests` in
   `test_feeds.py`.
7. If it returns publications, add or update a fixture.

### Change a query, filter or sort

- Query building and ordering: `database.py`.
- Search filters: `request_helpers.py`.
- Page setup and default sort: `pages.py`.
- Sort labels: `constants.py`.

Search results stop at 10,000 (`MAX_RESULTS`). Query text is cut to 200
characters and LoCC codes to 10. A search with no query or filter redirects
to `/opds/`.

### Change a publication field or link

Edit `publications.py`. Use `crosswalk_opds` for the full publication and
`crosswalk_opds_small` for list entries. Then regenerate the fixture.

### Change navigation, facets or links

- Feed shapes and URLs: `feeds.py`.
- Which groups and counts appear: `pages.py`.
- Curated shelves and homepage order: `constants.py` (`CuratedBookshelves`).

## Caching and headers

| Cache | Setting | Lifetime |
| --- | --- | --- |
| Fastly (CDN) | `Surrogate-Control: max-age=86400` in `OPDS_MOUNT_CONFIG` | 1 day |
| Worker process | `_CACHE`, an `ExpiringLRUCache` | 256 pages, 24 hours |

Fastly caches every OPDS page except search and errors. That includes the
book pages, which is fine because the catalog data only changes when the
materialized view refreshes once a day.

The worker cache holds fixed pages with few variants: navigation, the
index, and the bookshelf groups (one page per category, linked from the
index). The index is a single page with no variants, so it costs one
entry. Navigation pages are the bookshelf category list, the shelves in a
category, and the LoCC class lists. There are few of those and they are
small. Shelf, LoCC, subject and search book pages come in too many
variants to be worth the memory, so they are left to Fastly. Each worker
has its own copy of the worker cache.

| Cached in worker | Pages |
| --- | --- |
| Yes | Index, bookshelf groups, bookshelf and LoCC navigation |
| No | Shelf and LoCC book pages, `subjects`, `search`, `publications` |

Browsers get `Cache-Control: no-store` on every feed, set in
`OPDS_MOUNT_CONFIG`. The `/opds` tree turns off `tools.expires` so a handler
can override it. Fastly alone caches, through `Surrogate-Control`.
`_no_store()` also sets `Surrogate-Control` to `no-store`, so search and
error responses are never cached by Fastly or the browser.

Approximate page sizes: index 0.2 MB of JSON, bookshelf group pages 0.1 to
0.4 MB each, shelf and LoCC book pages about 30 KB, search about 32 KB.
Book pages live only at Fastly, so worker memory holds no copies of them.

If memory use is high:

- Lower the 256-page limit or the 24-hour timeout in `_CACHE`.
- Restart the workers to clear pages already in memory.

## Tests and fixtures

`publication.fixture.json` is the expected full publication for book 1342.
`_FIXTURE_ROW` in `test_feeds.py` is the input row. The test
`test_full_publication_matches_the_fixture` runs the real mapping and compares
the result with the file.

If the full publication output changes, rebuild the fixture by running
the tests with the update flag:

```bash
UPDATE_FIXTURE=1 .venv/bin/python -m unittest opds_catalog.test_feeds
```

Updating is opt-in, so a normal test run still fails when the output
changes and forces a review of the new fixture before committing it.

If the sample book changes, update `_FIXTURE_ROW` first and then regenerate.

To add a fixture:

1. Save the expected output as `name.fixture.json` in this directory.
2. Load it in `test_feeds.py` with `Path(__file__).with_name(...)`.
3. Add the input row and a test that calls the real function.

Fixtures are sample inputs and expected output, not database dumps.
