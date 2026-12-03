"""The movies and series suggested on the Search page while the search box is empty.

**For you** (card #123): the daily task (`find_candidates`, run by `refresh_suggestions`) asks TMDB for titles that
share the account's favourite genres, themes and people, best rated first and never by popularity, and saves them as
the account's candidates. When the page opens, `suggest` scores them against the account's taste (core/taste.py), so
a new rating or a dropped series changes the order at once, and TMDB is not asked.

**Popular** titles are what an account with too few signals gets, and what tops up a For you list shorter than 10: the
most popular titles in its most-watched genres, then TMDB's trending list. Each tile says why it is there.

What is left over is kept as spares, to replace a suggestion once it is added. Nothing here changes the account's data.
"""

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from . import taste, tmdb
from .models import Candidate, DroppedSeries, Rating, Title, ToWatchItem, Watch

# How many titles are suggested for movies, and as many for series.
HOW_MANY = 10
# How many of those 10 are popular titles in the account's genres, after its own For you titles (my decision on review),
# so a list from one's own taste still shows a little of what is popular now.
POPULAR_PER_TEN = 2
# How many of the account's genres the popular suggestions are picked from.
TOP_GENRES = 3
# How many of the account's titles of one kind must say something about its taste (core/taste.py) before For you is
# used. Fewer than that gives the popular suggestions, with a line asking for ratings.
MIN_SIGNALS = 5
# How many of the account's best traits the daily task asks TMDB about, one list per kind of trait.
TOP_TRAITS = {'genre': 3, 'keyword': 5, 'person': 3}

FEW_SIGNALS = 'Rate a few titles to make these yours.'
NOT_FOUND_YET = 'Suggestions from your own taste are worked out once a day: they will be here after the next update.'

POPULAR_REASON = {'before': 'Popular in your genres', 'name': '', 'after': ''}
TRENDING_REASON = {'before': 'Trending this week', 'name': '', 'after': ''}


def _watched_or_on_list(user, kind):
    """The titles of this kind that the account has watched (at least one watch) or has on its To Watch list now."""
    watched = Watch.objects.filter(user=user).values('title')
    on_list = ToWatchItem.objects.filter(user=user, removed_at=None).values('title')
    return Title.objects.filter(Q(id__in=watched) | Q(id__in=on_list), kind=kind)


def top_genres(user, kind):
    """TMDB's numbers for the (up to 3) genres that most of the account's titles of this kind have.

    Each title counts once for each of its genres, however many times it was watched. A tie goes to the lower number.
    A title saved before genres were kept has none, so it counts for nothing.
    """
    counts = {}
    for genres in _watched_or_on_list(user, kind).values_list('genres', flat=True):
        for genre in genres:
            counts[genre['id']] = counts.get(genre['id'], 0) + 1
    ranked = sorted(counts, key=lambda genre_id: (-counts[genre_id], genre_id))
    return ranked[:TOP_GENRES]


def _left_out(user, kind):
    """TMDB's ids of the titles of this kind that are never suggested: watched, on To Watch, a dropped series, or
    rated (stars or a note)."""
    mine = Q(id__in=DroppedSeries.objects.filter(user=user).values('title')) | Q(
        id__in=Rating.objects.filter(user=user).values('title')
    )
    more = Title.objects.filter(mine, kind=kind)
    return set(_watched_or_on_list(user, kind).values_list('tmdb_id', flat=True)) | set(
        more.values_list('tmdb_id', flat=True)
    )


def _tile(title, reason):
    """A saved title shaped like a search result, with the reason it is suggested."""
    keys = ('kind', 'tmdb_id', 'title', 'year', 'poster_url')
    return {**{key: getattr(title, key) for key in keys}, 'reason': reason}


def _popular(user, kind, taken):
    """The popular titles of this kind in the account's top genres, then (when fewer than 10, or it has no genres yet)
    this week's trending titles, each with its reason. None whose id is in `taken`, and `taken` gets their ids.
    Raises `tmdb.TmdbError`."""
    found = []

    def take(candidates, reason):
        for candidate in candidates:
            if candidate['tmdb_id'] not in taken:
                found.append({**candidate, 'reason': reason})
                taken.add(candidate['tmdb_id'])

    genre_ids = top_genres(user, kind)
    if genre_ids:
        take(tmdb.discover(kind, genre_ids), POPULAR_REASON)
    if len(found) < HOW_MANY:
        take(tmdb.trending(kind), TRENDING_REASON)
    return found


def suggest(user, kind, today):
    """The titles of this kind for this account, shaped like search results, each with its `reason`, as
    `(shown, spares, note)`. Raises `tmdb.TmdbError` when the popular titles are all there is and TMDB fails.

    With enough signals (`MIN_SIGNALS`), the account's candidates scored against its taste come first (`today`, the
    account's own day, is for how far a dropped series was watched): 8 of them, then 2 popular titles
    (`POPULAR_PER_TEN`), or more popular ones when fewer than 8 of its own are left. If TMDB fails, the For you titles
    fill the 10. The spares are the rest of its own, then the rest of the popular ones. With too few signals, or no
    candidates yet, only popular titles, and `note` says why. `shown` is up to 10 titles; `spares` is the rest, which
    the page keeps out of sight to replace a suggestion once it is added. A title is suggested once, and never when it
    is left out (see `_left_out`).
    """
    taken = _left_out(user, kind)
    signals = taste.signals(user, kind, today)
    if len(signals) < MIN_SIGNALS:
        return *_shown_and_spares(_popular(user, kind, taken)), FEW_SIGNALS
    candidates = Title.objects.filter(kind=kind, candidate__user=user)
    if not candidates.exists():
        return *_shown_and_spares(_popular(user, kind, taken)), NOT_FOUND_YET
    mine = []
    for title, _score, reason in taste.ranked(signals, candidates.exclude(tmdb_id__in=taken)):
        mine.append(_tile(title, reason))
        taken.add(title.tmdb_id)
    try:
        popular = _popular(user, kind, taken)
    except tmdb.TmdbError:
        if not mine:
            raise
        popular = []
    # 8 of mine, then 2 popular. Fewer popular: more of mine. Fewer of mine: more popular.
    how_many_mine = max(HOW_MANY - POPULAR_PER_TEN, HOW_MANY - len(popular))
    shown = mine[:how_many_mine]
    used = HOW_MANY - len(shown)
    shown += popular[:used]
    return shown, mine[how_many_mine:] + popular[used:], ''


def _shown_and_spares(found):
    return found[:HOW_MANY], found[HOW_MANY:]


# The daily part: TMDB is asked here, and only here.

DETAIL_FIELDS = ('genres', 'keywords', 'makers', 'cast')


def save_details(title):
    """Ask TMDB for what the For you suggestions compare (genres, keywords, makers, cast) and save it on the title. TMDB is asked first, so when it fails (it raises `tmdb.TmdbError`) nothing is saved."""
    details = tmdb.get_details(title.kind, title.tmdb_id)
    for field in DETAIL_FIELDS:
        setattr(title, field, details[field])
    title.details_saved_at = timezone.now()
    title.save(update_fields=[*DETAIL_FIELDS, 'details_saved_at'])


def _saved_with_details(kind, found):
    """Our own saved copy of a title TMDB found, with its details: saved now if nobody saved it yet (design rule 6),
    and its details asked once if they are missing."""
    title = Title.objects.filter(kind=kind, tmdb_id=found['tmdb_id']).first()
    if title is None:
        details = tmdb.get_details(kind, found['tmdb_id'])
        keys = ('title', 'year', 'poster_url', 'backdrop_url', 'overview', 'runtime', *DETAIL_FIELDS)
        saved = {key: details[key] for key in keys}
        title, _ = Title.objects.get_or_create(
            kind=kind, tmdb_id=found['tmdb_id'], defaults={**saved, 'details_saved_at': timezone.now()}
        )
    if title.details_saved_at is None:
        save_details(title)
    return title


def _best(weights, names, how_many):
    """The ids of the account's best liked traits of these kinds (like {'maker', 'cast'}), at most `how_many`: only
    those it likes (above zero), the most liked first, a tie to the lower number."""
    liked = [(weight, value) for (name, value), weight in weights.items() if name in names and weight > 0]
    return [value for _, value in sorted(liked, key=lambda pair: (-pair[0], pair[1]))[:how_many]]


def find_candidates(user, kind, today):
    """Find and save this account's For you candidates of this kind, replacing yesterday's. Returns how many, or None
    when the account has too few signals (then TMDB is not asked and nothing changes). Raises `tmdb.TmdbError`, and
    then yesterday's candidates stay.

    1. The details of the account's own titles are asked from TMDB once (each title only the first time).
    2. TMDB's discover lists are asked for titles with any of its 3 best genres, any of its 5 best keywords and, for
       movies, any of its 3 best people (TMDB cannot look for series by person): best rated first, with enough votes.
    3. Each title found that is not left out is saved with its details (asked once), and becomes a candidate.
    """
    signals = taste.signals(user, kind, today)
    if len(signals) < MIN_SIGNALS:
        return None
    for signal in signals:
        if signal.title.details_saved_at is None:
            save_details(signal.title)
    weights = taste.profile(signals)
    queries = []
    for key, names, filter_name in (
        ('genre', {'genre'}, 'with_genres'),
        ('keyword', {'keyword'}, 'with_keywords'),
        ('person', {'maker', 'cast'}, 'with_people'),
    ):
        if filter_name == 'with_people' and kind != 'movie':
            continue
        best = _best(weights, names, TOP_TRAITS[key])
        if best:
            # A pipe between numbers means "any of them".
            queries.append({filter_name: '|'.join(str(value) for value in best)})

    taken = _left_out(user, kind)
    found = {}
    for query in queries:
        for title in tmdb.discover_rated(kind, query):
            if title['tmdb_id'] not in taken:
                found.setdefault(title['tmdb_id'], title)
    titles = [_saved_with_details(kind, title) for title in found.values()]
    with transaction.atomic():
        Candidate.objects.filter(user=user, title__kind=kind).delete()
        Candidate.objects.bulk_create([Candidate(user=user, title=title) for title in titles])
    return len(titles)
