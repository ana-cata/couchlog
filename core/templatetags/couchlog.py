"""Filters that show TMDB's English words in the page's language (core/tmdb_words.py). Load with {% load couchlog %}."""

from django import template

from .. import tmdb_words

register = template.Library()


@register.filter
def kind_name(kind):
    """{{ title.kind|kind_name }}: 'Movie' or 'Series' (one title)."""
    return tmdb_words.kind_name(kind)


@register.filter
def genre_name(name):
    """{{ genre.name|genre_name }}: a TMDB genre."""
    return tmdb_words.genre_name(name)
