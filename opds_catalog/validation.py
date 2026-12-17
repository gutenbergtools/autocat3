"""
validation.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

Validate documents against the official OPDS 2.0 JSON Schemas.

Schemas are downloaded from specs.opds.io and readium.org when first needed,
then cached in memory. Validation therefore needs network access on its first
call in each process, but never uses vendored schema files.

"""

import re
from functools import lru_cache

import jsonschema
import requests
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT7

FEED_SCHEMA = "https://specs.opds.io/schema/feed.schema.json"
PUBLICATION_SCHEMA = "https://specs.opds.io/schema/publication.schema.json"
_NAMED_GROUP = re.compile(r"\(\?<([A-Za-z][A-Za-z0-9_]*)>")


def _python_patterns(value):
    """Translate ECMAScript named groups for Python's regular expressions."""
    if isinstance(value, dict):
        return {key: _python_patterns(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_python_patterns(item) for item in value]
    if isinstance(value, str):
        return _NAMED_GROUP.sub(r"(?P<\1>", value)
    return value


@lru_cache(maxsize=None)
def _resource(url):
    """Download one schema and turn it into a referencing Resource."""
    response = requests.get(url, timeout=30)
    response.raise_for_status()
    schema = _python_patterns(response.json())
    return Resource.from_contents(schema, default_specification=DRAFT7)


@lru_cache(maxsize=2)
def _validator(url):
    registry = Registry(retrieve=_resource)
    return jsonschema.Draft7Validator(_resource(url).contents, registry=registry)


def validate_feed(document):
    """Raise ValidationError if an OPDS catalog feed is invalid."""
    _validator(FEED_SCHEMA).validate(document)


def validate_publication(document):
    """Raise ValidationError if an OPDS publication is invalid."""
    _validator(PUBLICATION_SCHEMA).validate(document)
