"""
constants.py

Copyright 2026 by Zachary Rosario

Distributable under the GNU General Public License Version 3 or newer.

Enums and constants shared by the OPDS catalog modules. Constants that
only one module uses stay next to the code that uses them.

"""

from enum import Enum
from typing import Optional, Tuple

__all__ = [
    "OrderBy",
    "SortDirection",
    "Crosswalk",
    "CuratedBookshelves",
    "BOOKSHELF_CATEGORY_PREFIX",
    "Endpoint",
    "OPDS_TYPE",
    "OPDS_PUBLICATION_TYPE",
    "SEARCH_TEMPLATE",
    "SORT_FACETS",
    "COMMON_LANGUAGES",
    "SAMPLE_LIMIT",
    "SEASONAL_SHELVES",
    "MAX_RESULTS",
    "MAX_QUERY_LENGTH",
    "MAX_LOCC_LENGTH",
]

# Automatically assigned shelves live in the `bookshelves` table as
# "Category: <label>" rows. The prefix is dropped when they are named in a
# publication's subjects.
BOOKSHELF_CATEGORY_PREFIX = "Category: "


class Endpoint:
    """The paths served under /opds.

    Plain strings in a namespace, so they drop straight into f-strings and
    URL builders (an Enum member would not, on Python 3.9).
    """

    ROOT = "/opds/"
    SEARCH = "/opds/search"
    BOOKSHELVES = "/opds/bookshelves"
    LOCCS = "/opds/loccs"
    SUBJECTS = "/opds/subjects"
    PUBLICATIONS = "/opds/publications"


OPDS_TYPE = "application/opds+json"
OPDS_PUBLICATION_TYPE = "application/opds-publication+json"

# Only the user-facing search fields are advertised to clients. /opds/search
# also accepts lang, sort, sort_order, locc, author_id, subject_id,
# bookshelf_id, and modified_since for facet/scope carry-over, but those are
# kept out of the template so clients don't surface them as search inputs.
SEARCH_TEMPLATE = f"{Endpoint.SEARCH}{{?query}}"

# (sort, sort_order, title) entries of the "Sort By" facet, in display order.
# Relevance is only offered for text searches.
SORT_FACETS = (
    ("downloads", "desc", "Most Popular"),
    ("release_date", "desc", "Newest"),
    ("relevance", "", "Relevance"),
    ("title", "asc", "Title (A-Z)"),
    ("author", "asc", "Author (A-Z)"),
)

# Deep pages all cost the same as the last page because the exact count
# scans the whole match set. Ten thousand results is deep enough for a
# catalog client and keeps a single request bounded.
MAX_RESULTS = 10_000

# Long free text only makes the tsquery parser do more work.
MAX_QUERY_LENGTH = 200
MAX_LOCC_LENGTH = 10

# Most common Gutenberg languages first. Names come from the catalog langs
# table (catalog.langname), same as search, with GutenbergGlobals
# language_map as the fallback.
COMMON_LANGUAGES = (
    "en fr de fi nl it pt es zh la el grc hu sv da no pl ru cs ja".split()
)

# Books shown in each preview group of the index and category feeds.
SAMPLE_LIMIT = 15

# Featured homepage shelves by month, most important first. The first
# shelf is the month's core and always leads the homepage. The rest rotate
# into the second slot daily. Names match the bookshelves table.
SEASONAL_SHELVES = {
    1: ((6, "African American Writers"), (13, "Best Books Ever Listings"),
        (82, "Adventure"), (68, "Science Fiction")),
    2: ((6, "African American Writers"), (47, "Love"), (60, "Poetry"),
        (39, "Gothic Fiction")),
    3: ((403, "Science Fiction by Women"), (115, "Botany"),
        (154, "Animals-Wild-Birds")),
    4: ((60, "Poetry"), (115, "Botany"),
        (216, "Children's Myths, Fairy Tales, etc."), (150, "Animal")),
    5: ((20, "Children's Literature"), (240, "Mother Earth"), (75, "Travel"),
        (41, "Historical Fiction")),
    6: ((6, "African American Writers"), (75, "Travel"), (82, "Adventure"),
        (152, "Animals-Wild")),
    7: ((75, "Travel"), (82, "Adventure"), (152, "Animals-Wild")),
    8: ((75, "Travel"), (82, "Adventure"), (152, "Animals-Wild")),
    9: ((67, "School Stories"), (20, "Children's Literature"),
        (46, "Language Education")),
    10: ((42, "Horror"), (39, "Gothic Fiction"), (30, "Detective Fiction")),
    11: ((419, "Cookbooks and Cooking"), (16, "Biographies"),
         (142, "World War I"), (141, "US Civil War")),
    12: ((23, "Christmas"), (22, "Children's Picture Books"),
         (20, "Children's Literature")),
}


class OrderBy(str, Enum):
    """Sort options."""

    RELEVANCE = "relevance"
    DOWNLOADS = "downloads"
    TITLE = "title"
    AUTHOR = "author"
    RELEASE_DATE = "release_date"
    FILEMTIME = "filemtime"


class SortDirection(str, Enum):
    ASC = "asc"
    DESC = "desc"


class Crosswalk(str, Enum):
    OPDS = "opds"
    OPDS_SMALL = "opds_small"


class CuratedBookshelves(Enum):
    """Curated groupings of the volunteer-made Project Gutenberg bookshelves.

    gutenberg.org shows the same shelves as its "Reading Lists". Only
    shelves with something to browse are listed: topic shelves need at least
    10 books, magazine runs 40 and other-language shelves 50. Books filed on
    the automatically assigned "Category: ..." shelves are not listed here.
    The classification browse is the way to reach those books by topic.

    Each shelf is (bookshelves.pk, display label). Labels are the names the
    gutenberg.org Reading Lists page uses. The primary keys are stable for
    this catalog, so navigation does not look them up on load.
    """

    LITERATURE = (
        "Literature Shelves",
        (
            (82, "Adventure"),
            (6, "African American Writers"),
            (28, "Crime Fiction"),
            (30, "Detective Fiction"),
            (33, "Erotic Fiction"),
            (36, "Fantasy"),
            (39, "Gothic Fiction"),
            (41, "Historical Fiction"),
            (42, "Horror"),
            (44, "Humor"),
            (49, "Movie Books"),
            (55, "One Act Plays"),
            (58, "Pirates, Buccaneers, Corsairs, etc."),
            (60, "Poetry"),
            (62, "Precursors of Science Fiction"),
            (68, "Science Fiction"),
            (403, "Science Fiction by Women"),
            (69, "Short Stories"),
            (77, "Western"),
        ),
    )
    CHILDREN_YOUNG_ADULT = (
        "Children & Young Adult Shelves",
        (
            (213, "Children's Anthologies"),
            (17, "Children's Book Series"),
            (18, "Children's Fiction"),
            (19, "Children's History"),
            (215, "Children's Instructional Books"),
            (20, "Children's Literature"),
            (216, "Children's Myths, Fairy Tales, etc."),
            (22, "Children's Picture Books"),
            (218, "Children's Verse"),
            (23, "Christmas"),
            (67, "School Stories"),
        ),
    )
    RECOMMENDED_LISTS = (
        "Recommended & Award Shelves",
        (
            (422, "Banned Books List from the American Library Association"),
            (336, "Banned Books from Anne Haight's list"),
            (13, "Best Books Ever Listings"),
            (420, "Best Loved Spanish Literary Classics"),
            (159, "Bestsellers, American, 1895-1923"),
            (40, "Harvard Classics"),
            (705, "Nobel Prizes in Literature"),
        ),
    )
    HISTORY_WARS = (
        "History & Wars Shelves",
        (
            (8, "Anthropology"),
            (9, "Archaeology"),
            (16, "Biographies"),
            (137, "Boer War"),
            (24, "Classical Antiquity"),
            (149, "Napoleonic Era"),
            (53, "Native America"),
            (70, "Slavery"),
            (141, "US Civil War"),
            (142, "World War I"),
            (325, "World War II"),
        ),
    )
    COUNTRIES_REGIONS = (
        "Countries & Regions Shelves",
        (
            (5, "Africa"),
            (112, "Argentina"),
            (113, "Australia"),
            (181, "CIA World Factbooks"),
            (118, "Canada"),
            (121, "Egypt"),
            (122, "France"),
            (123, "Germany"),
            (124, "Greece"),
            (45, "India"),
            (127, "Italy"),
            (130, "New Zealand"),
            (135, "South Africa"),
            (71, "South America"),
            (76, "United Kingdom"),
            (136, "United States"),
        ),
    )
    SCIENCE_TECHNOLOGY = (
        "Science & Technology Shelves",
        (
            (101, "Astronomy"),
            (201, "Biology"),
            (115, "Botany"),
            (211, "Chemistry"),
            (419, "Cookbooks and Cooking"),
            (27, "Crafts"),
            (227, "Geology"),
            (146, "Manufacturing"),
            (102, "Mathematics"),
            (158, "Photography"),
            (103, "Physics"),
            (110, "Physiology"),
            (143, "Technology"),
            (706, "Women in Science, Technology, Engineering, and Mathematics"),
            (147, "Woodwork"),
            (303, "Zoology"),
        ),
    )
    NATURE_ANIMALS_TRAVEL = (
        "Nature, Animals & Travel Shelves",
        (
            (150, "Animal"),
            (151, "Animals-Domestic"),
            (152, "Animals-Wild"),
            (154, "Animals-Wild-Birds"),
            (155, "Animals-Wild-Insects"),
            (156, "Animals-Wild-Mammals"),
            (157, "Animals-Wild-Reptiles and Amphibians"),
            (153, "Animals-Wild-Trapping"),
            (43, "Horticulture"),
            (54, "Natural History"),
            (144, "Scouts"),
            (75, "Travel"),
            (80, "Women's Travel Journals"),
        ),
    )
    ARTS_MUSIC = (
        "Arts & Music Shelves",
        (
            (10, "Architecture"),
            (11, "Art"),
            (400, "Famous Scots Series"),
            (402, "Masterpieces in Colour"),
            (401, "Mediæval Town Series"),
            (50, "Music"),
            (56, "Opera"),
        ),
    )
    RELIGION_PHILOSOPHY = (
        "Religion, Philosophy & Mythology Shelves",
        (
            (160, "Arthurian Legends"),
            (114, "Bahá'í Faith"),
            (116, "Buddhism"),
            (119, "Christianity"),
            (37, "Folklore"),
            (125, "Hinduism"),
            (126, "Islam"),
            (128, "Judaism"),
            (404, "Latter Day Saints"),
            (52, "Mythology"),
            (132, "Paganism"),
            (57, "Philosophy"),
            (78, "Witchcraft"),
        ),
    )
    SOCIETY_LAW_EDUCATION = (
        "Society, Law & Education Shelves",
        (
            (7, "Anarchism"),
            (15, "Bibliomania"),
            (205, "British Law"),
            (29, "Crime Nonfiction"),
            (34, "Esperanto"),
            (38, "German Language Books"),
            (46, "Language Education"),
            (48, "Medicine"),
            (61, "Politics"),
            (64, "Psychology"),
            (66, "Reference"),
            (134, "Sociology"),
            (72, "Suffrage"),
            (302, "United States Law"),
        ),
    )
    PERIODICALS = (
        "Magazine Shelves",
        (
            (198, "Astounding Stories"),
            (204, "Blackwood's Edinburgh Magazine"),
            (210, "Chambers's Edinburgh Journal"),
            (25, "Contemporary Reviews"),
            (221, "De Aarde en haar Volken"),
            (232, "Harper's Young People"),
            (235, "L'Illustration"),
            (236, "Lippincott's Magazine"),
            (245, "Notes and Queries"),
            (252, "Punch"),
            (256, "Scientific American"),
            (262, "The American Missionary"),
            (266, "The Atlantic Monthly"),
            (278, "The Girls Own Paper"),
            (279, "The Great Round World And What Is Going On In It"),
            (289, "The Mentor"),
            (290, "The Mirror of Literature, Amusement, and Instruction"),
            (294, "The Nursery"),
        ),
    )
    WORLD_LANGUAGES = (
        "World Languages Shelves",
        (
            (382, "French - Biographie, Mémoires, Journal intime, Correspondance"),
            (309, "French - Histoire"),
            (311, "French - Jeunesse"),
            (313, "French - Littérature"),
            (395, "French - Nouveautés"),
            (317, "French - Nouvelles"),
            (386, "French - Peuples et Sociétés"),
            (381, "French - Philosophie, Religion et Morale"),
            (388, "French - Politique"),
            (35, "French - Poésie"),
            (322, "French - Sciences et Techniques"),
            (396, "French - Séduction et libertinage"),
            (323, "French - Théâtre"),
            (397, "French - Voyages et pays"),
            (377, "German - Drama"),
            (376, "German - Kinderbuch"),
            (375, "German - Lyrik"),
            (374, "German - Prosa"),
            (378, "German - Sachbuch"),
            (358, "Italian - Poesia"),
            (360, "Italian - Racconti"),
            (362, "Italian - Romanzi"),
            (367, "Italian - Storia"),
            (369, "Italian - Teatro in prosa"),
            (97, "Portuguese - Poesia"),
        ),
    )

    @property
    def genre(self) -> str:
        return self.value[0]

    @property
    def shelves(self) -> Tuple[Tuple[int, str], ...]:
        """(bookshelves.pk, display label) pairs."""
        return self.value[1]

    @property
    def shelf_names(self) -> Tuple[str, ...]:
        """Display labels for this category's shelves."""
        return tuple(name for _, name in self.shelves)

    @classmethod
    def named(cls, name: str) -> Optional["CuratedBookshelves"]:
        """The category with this member name, or None."""
        return cls.__members__.get(name)

    @classmethod
    def for_shelf(cls, shelf_id: int) -> Optional["CuratedBookshelves"]:
        """The category containing a shelf id, or None."""
        return next((cat for cat in cls if shelf_id in dict(cat.shelves)), None)
