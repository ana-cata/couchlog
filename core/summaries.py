"""The summary a title's page and a quiz card show: in Portuguese when the page is, else in English (docs/language.md).

The Portuguese one comes with the title's details when it is first saved (core/tmdb.py). A title saved before it was
kept gets it here, the first time a Portuguese page needs it: one small TMDB call, then saved. When TMDB has none, or
does not answer, the English one shows.
"""

from . import tmdb
from .language import in_portuguese
from .models import Title


def _value(item, key):
    """A field of a saved title or of TMDB's details (a dict)."""
    return item.get(key) if isinstance(item, dict) else getattr(item, key, None)


def summary(item):
    """The summary to show for a saved title or for TMDB's details of one. Empty when there is none at all."""
    english = _value(item, 'overview') or ''
    if not in_portuguese():
        return english
    portuguese = _value(item, 'overview_pt')
    if portuguese is None:
        portuguese = _ask(_value(item, 'kind'), _value(item, 'tmdb_id'))
    return portuguese or english


def _ask(kind, tmdb_id):
    """Ask TMDB for the Portuguese summary and save it on our copy of the title, if we have one. When TMDB does not
    answer nothing is saved, so it is asked again next time."""
    try:
        portuguese = tmdb.get_portuguese_overview(kind, tmdb_id)
    except tmdb.TmdbError:
        return ''
    Title.objects.filter(kind=kind, tmdb_id=tmdb_id, overview_pt=None).update(overview_pt=portuguese)
    return portuguese
