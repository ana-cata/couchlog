"""The words TMDB gives in English that are shown in the page's language: genre names, a series' status and a title's
kind (docs/language.md). They are saved in English, as TMDB gives them; only the page shows them translated.

TMDB's lists of genres and statuses are fixed and short, so each is marked here once for translation. A word TMDB adds
later shows in English until it is added here.
"""

from django.utils.translation import pgettext


def pgettext_noop(context, message):
    """Marks a sentence with its context for the translation file (`manage.py translations`) and changes nothing."""
    return message


# TMDB's genre names, movies and series together, in English as TMDB gives them.
GENRES = [
    pgettext_noop('genre', 'Action'),
    pgettext_noop('genre', 'Action & Adventure'),
    pgettext_noop('genre', 'Adventure'),
    pgettext_noop('genre', 'Animation'),
    pgettext_noop('genre', 'Comedy'),
    pgettext_noop('genre', 'Crime'),
    pgettext_noop('genre', 'Documentary'),
    pgettext_noop('genre', 'Drama'),
    pgettext_noop('genre', 'Family'),
    pgettext_noop('genre', 'Fantasy'),
    pgettext_noop('genre', 'History'),
    pgettext_noop('genre', 'Horror'),
    pgettext_noop('genre', 'Kids'),
    pgettext_noop('genre', 'Music'),
    pgettext_noop('genre', 'Mystery'),
    pgettext_noop('genre', 'News'),
    pgettext_noop('genre', 'Reality'),
    pgettext_noop('genre', 'Romance'),
    pgettext_noop('genre', 'Sci-Fi & Fantasy'),
    pgettext_noop('genre', 'Science Fiction'),
    pgettext_noop('genre', 'Soap'),
    pgettext_noop('genre', 'Talk'),
    pgettext_noop('genre', 'Thriller'),
    pgettext_noop('genre', 'TV Movie'),
    pgettext_noop('genre', 'War'),
    pgettext_noop('genre', 'War & Politics'),
    pgettext_noop('genre', 'Western'),
]

# What TMDB says about a series: still running, ended and so on.
STATUSES = [
    pgettext_noop('series status', 'Returning Series'),
    pgettext_noop('series status', 'Planned'),
    pgettext_noop('series status', 'In Production'),
    pgettext_noop('series status', 'Ended'),
    pgettext_noop('series status', 'Canceled'),
    pgettext_noop('series status', 'Pilot'),
]


def genre_name(name):
    """A TMDB genre name in the page's language; one we do not know stays as TMDB gave it."""
    return pgettext('genre', name) if name in GENRES else name


def status_name(status):
    """A series' TMDB status in the page's language; one we do not know stays as TMDB gave it."""
    return pgettext('series status', status) if status in STATUSES else status


def kind_name(kind):
    """'Movie' or 'Series' for one title, in the page's language. `kind` is 'movie' or 'series'."""
    return pgettext('one title', 'Series') if kind == 'series' else pgettext('one title', 'Movie')
