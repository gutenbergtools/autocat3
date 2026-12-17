"""
__init__.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

opds_catalog: everything below HTTP for the OPDS 2.0 feed (OPDS2.py).

database.py runs queries against the mv_books_dc materialized view,
publications.py shapes its rows into OPDS publications, and feeds.py
assembles those into feed documents.

Tests and the golden publication fixture live in test_feeds.py. Rebuild
the fixture with `UPDATE_FIXTURE=1 python3 -m unittest
opds_catalog.test_feeds` after changing the publication crosswalk.

See README.md in this directory for a tour of the modules, common changes,
debugging, cache and fixture instructions.

"""
