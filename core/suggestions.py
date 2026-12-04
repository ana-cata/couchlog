"""The movies and series suggested on the Search page while the search box is empty.

**For you** (card #123): the daily task (`find_candidates`, run by `refresh_suggestions`) asks TMDB for titles that
share the account's favourite genres, themes and people, best rated first and never by popularity, and saves them as
the account's candidates. When the page opens, `suggest` scores them against the account's taste (core/taste.py), so
a new rating or a dropped series changes the order at once, and TMDB is not asked.

**Popular** titles are what an account with too few signals gets, and what tops up a For you list shorter than 10: the
most popular titles in its most-watched genres, then TMDB's trending list. Each tile says why it is there.

What is left over is kept as spares, to replace a suggestion once it is added. Showing the suggestions changes nothing.

**Show others** (card #139): ↻ sends the titles on screen to the end of the line (`show_others`, a `SentAway` row
each), and Undo puts them back (`undo_show_others`).
"""

from datetime import timedelta

from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from django.utils.translation import gettext_lazy

from . import taste, tmdb
from .models import (
    Candidate,
    DroppedSeries,
    Rating,
    SentAway,
    Title,
    ToWatchItem,
    Watch,
)

# How many titles are suggested for movies, and as many for series.
HOW_MANY = 10
# How many of those 10 are popular titles in the account's genres, after its own For you titles: half (my decision on
# review), so a list from one's own taste still shows what is popular now.
POPULAR_PER_TEN = 5
# How many of the account's genres the popular suggestions are picked from.
TOP_GENRES = 3
# How many of the account's titles of one kind must say something about its taste (core/taste.py) before For you is
# used. Fewer than that gives the popular suggestions, with a line asking for ratings.
MIN_SIGNALS = 5
# How many of the account's best traits the daily task asks TMDB about, one list per kind of trait.
TOP_TRAITS = {'genre': 3, 'keyword': 5, 'person': 3}

# How long the Undo of ↻ "Show others" shows on the page (my decision on card #139: 2 seconds), and how long after a
# press the server still accepts it: a little longer, so a press in the last moment is not refused because the request
# took a moment to arrive.
UNDO_SHOWN_FOR = 2
UNDO_ACCEPTED = timedelta(seconds=5)

FEW_SIGNALS = gettext_lazy('Rate a few titles to make these yours.')
NOT_FOUND_YET = gettext_lazy(
    'Suggestions from your own taste are worked out once a day: they will be here after the next update.'
)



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


def _tile(title):
    """A saved title shaped like a search result."""
    keys = ('kind', 'tmdb_id', 'title', 'year', 'poster_url')
    return {key: getattr(title, key) for key in keys}


def _popular(user, kind, taken):
    """The popular titles of this kind in the account's top genres, then (when fewer than 10, or it has no genres yet)
    this week's trending titles. None whose id is in `taken`, and `taken` gets their ids.
    Raises `tmdb.TmdbError`."""
    found = []

    def take(candidates):
        for candidate in candidates:
            if candidate['tmdb_id'] not in taken:
                found.append(candidate)
                taken.add(candidate['tmdb_id'])

    genre_ids = top_genres(user, kind)
    if genre_ids:
        take(tmdb.discover(kind, genre_ids))
    if len(found) < HOW_MANY:
        take(tmdb.trending(kind))
    return found


def _lines(user, kind, today):
    """The account's two lines of this kind, before anything sent away goes to the back, as `(mine, popular, note)`:
    its For you titles best first and the popular ones. Raises `tmdb.TmdbError` when the popular titles are all there
    is and TMDB fails.

    With enough signals (`MIN_SIGNALS`), `mine` is the account's candidates scored against its taste (`today`, the
    account's own day, is for how far a dropped series was watched). If TMDB fails then, `popular` is empty. With too
    few signals, or no candidates yet, `mine` is empty and `note` says why. A title is in one line only, and never
    when it is left out (see `_left_out`).
    """
    taken = _left_out(user, kind)
    signals = taste.signals(user, kind, today)
    if len(signals) < MIN_SIGNALS:
        return [], _popular(user, kind, taken), FEW_SIGNALS
    candidates = Title.objects.filter(kind=kind, candidate__user=user)
    if not candidates.exists():
        return [], _popular(user, kind, taken), NOT_FOUND_YET
    mine = []
    for title, _score in taste.ranked(signals, candidates.exclude(tmdb_id__in=taken)):
        mine.append(_tile(title))
        taken.add(title.tmdb_id)
    try:
        popular = _popular(user, kind, taken)
    except tmdb.TmdbError:
        if not mine:
            raise
        popular = []
    return mine, popular, ''


def _to_the_back(line, sent_away):
    """The line with the titles sent away (`sent_away`, TMDB's number → when) at the end: first those never sent away,
    in their own order, then the others, the one sent away longest ago first. So once every title was sent away, the
    first ones sent away come first again: the line starts again from the top."""
    kept = [tile for tile in line if tile['tmdb_id'] not in sent_away]
    # `sorted` keeps the line's own order for titles sent away together.
    back = sorted((tile for tile in line if tile['tmdb_id'] in sent_away), key=lambda tile: sent_away[tile['tmdb_id']])
    return kept + back


def _shown_and_spares(user, kind, mine, popular):
    """What the page shows (up to 10 titles) and the spares it keeps out of sight to replace a suggestion once it is
    added. Each line has its titles sent away moved to its end first, so ↻ moves both lines on and each press still
    shows 5 of mine and 5 popular (my decision on card #139).

    5 of mine, then 5 popular (`POPULAR_PER_TEN`), or more of one when the other runs short. The spares are the rest
    of mine, then the rest of the popular ones."""
    sent_away = dict(SentAway.objects.filter(user=user, kind=kind).values_list('tmdb_id', 'sent_away_at'))
    mine, popular = _to_the_back(mine, sent_away), _to_the_back(popular, sent_away)
    how_many_mine = max(HOW_MANY - POPULAR_PER_TEN, HOW_MANY - len(popular))
    shown = mine[:how_many_mine]
    used = HOW_MANY - len(shown)
    shown += popular[:used]
    return shown, mine[how_many_mine:] + popular[used:]


def suggest(user, kind, today):
    """The titles of this kind for this account, shaped like search results, as `(shown, spares, note)` (see `_lines`
    and `_shown_and_spares`). Raises `tmdb.TmdbError` when the popular titles are all there is and TMDB fails."""
    mine, popular, note = _lines(user, kind, today)
    return *_shown_and_spares(user, kind, mine, popular), note


def show_others(user, kind, today, on_screen):
    """↻ "Show others": send the titles on screen to the end of the account's line of this kind, and return what the
    page shows now, like `suggest`, with how many titles were sent away. Raises `tmdb.TmdbError` like `suggest`, and
    then nothing is sent away.

    `on_screen` is TMDB's numbers of the tiles on the page (which may include spares that replaced added titles). Only
    those in the account's own line count, at most 10, so a made-up number is never saved. With none given (the form
    without htmx), the titles the page would show now are sent away."""
    mine, popular, note = _lines(user, kind, today)
    in_line = {tile['tmdb_id'] for tile in mine + popular}
    if not on_screen:
        on_screen = [tile['tmdb_id'] for tile in _shown_and_spares(user, kind, mine, popular)[0]]
    sending = list(dict.fromkeys(number for number in on_screen if number in in_line))[:HOW_MANY]
    now = timezone.now()
    with transaction.atomic():
        for number in sending:
            row, created = SentAway.objects.get_or_create(
                user=user, kind=kind, tmdb_id=number, defaults={'sent_away_at': now}
            )
            if not created:
                row.before, row.sent_away_at = row.sent_away_at, now
                row.save(update_fields=['before', 'sent_away_at'])
    return *_shown_and_spares(user, kind, mine, popular), note, len(sending)


def undo_show_others(user, kind):
    """Undo the account's last ↻ press of this kind: its titles go back to where they were in the line. Only within
    `UNDO_ACCEPTED` of the press. Returns whether anything was undone."""
    last = SentAway.objects.filter(user=user, kind=kind).aggregate(last=Max('sent_away_at'))['last']
    if last is None or last < timezone.now() - UNDO_ACCEPTED:
        return False
    with transaction.atomic():
        for row in SentAway.objects.filter(user=user, kind=kind, sent_away_at=last):
            if row.before is None:
                row.delete()
            else:
                row.sent_away_at, row.before = row.before, None
                row.save(update_fields=['sent_away_at', 'before'])
    return True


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
        keys = ('title', 'year', 'poster_url', 'backdrop_url', 'overview', 'overview_pt', 'runtime', *DETAIL_FIELDS)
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
