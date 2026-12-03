"""The mood quiz, "What to watch now" (card #140): what I want to watch right now, from a few swipes.

There is no web page here, so it is easy to test. It reuses the traits of the "For you" suggestions (core/taste.py)
and adds one: the length (short or long).

- **The answers** are not saved anywhere: the page sends them all back with each new answer, as text like
  "603:yes,27205:no" (`parse`), and everything is worked out again from them. Only + changes data (it puts the title on
  To Watch, in core/views.py).
- **The mood** gives each answer's points (`ANSWERS`) to every trait of its card (`mood`). A title's **score** adds up
  the mood's points of its traits, each times what that kind of trait counts (`TRAIT_POINTS`, from For you).
- **The next card** (`next_card`) is a title from my To Watch list with the best score, or now and then the one the
  quiz knows least about. Some cards are **new titles** from TMDB (`is_new_turn`), taken in turn from three lists:
  popular titles that fit the mood, the best rated that fit it, and what is trending this week (`_found_new`). Movies
  and series never mix.
- **The results** (`new_ideas`) are new titles only (my decision): never titles that were on my lists.
"""

from . import suggestions, taste, tmdb
from .models import DroppedSeries, Title, ToWatchItem, Watch

# The points each answer gives to every trait of its card. + adds the title to To Watch too.
ANSWERS = {'add': 2, 'yes': 1, 'unsure': 0.5, 'no': -1}
# Under this many minutes, a movie (or a series' episode) is short; from it on, long (my decision on the card).
SHORT_UNDER = {'movie': 100, 'series': 30}
# What one shared trait counts: For you's points, and the length.
TRAIT_POINTS = {**taste.TRAIT_POINTS, 'length': 1}
# Every 5th card from my list is the one the quiz knows least about, to test something new.
TRY_SOMETHING_ELSE_EVERY = 5
# How many new ideas the results show.
NEW_IDEAS = 5
# How many of the mood's best traits are looked for on TMDB (a popular and a best-rated list each).
TRAITS_TRIED = 3
# More answers than this are not read: nobody swipes that much, and the form stays small.
MAX_ANSWERS = 300


def is_new_turn(number):
    """Whether card number `number` (the first is 1) is a new title: every 3rd card up to the 6th, then every 2nd
    (my decision on the card), so more new titles come as the mood gets clearer."""
    return number % 3 == 0 if number <= 6 else number % 2 == 0


def parse(text):
    """The answers in the text the page sends back, as [(TMDB number, answer)], in order. Anything that is not a
    number and a known answer is skipped, and a title answered twice counts once (the first time)."""
    found, seen = [], set()
    for part in (text or '').split(',')[:MAX_ANSWERS]:
        number, _, answer = part.partition(':')
        if number.isdigit() and answer in ANSWERS and int(number) not in seen:
            seen.add(int(number))
            found.append((int(number), answer))
    return found


def as_text(answers):
    """The answers as the text the page sends back (see `parse`)."""
    return ','.join(f'{number}:{answer}' for number, answer in answers)


def traits(title):
    """For you's traits of a title (core/taste.py), and its length when it is known: ('length', 'short') or
    ('length', 'long'). A series' length is its typical episode."""
    found = taste.traits(title)
    if title.runtime:
        found.add(('length', 'short' if title.runtime < SHORT_UNDER[title.kind] else 'long'))
    return found


def answered_titles(kind, answers):
    """The saved titles of the answers, as [(title, answer)], in order. A number with no saved title of this kind is
    skipped, so a made-up number counts for nothing."""
    numbers = [number for number, _ in answers]
    titles = {title.tmdb_id: title for title in Title.objects.filter(kind=kind, tmdb_id__in=numbers)}
    return [(titles[number], answer) for number, answer in answers if number in titles]


def mood(answered):
    """The mood as one table: each trait of the answered titles, with the points of their answers added up."""
    points = {}
    for title, answer in answered:
        for trait in traits(title):
            points[trait] = points.get(trait, 0) + ANSWERS[answer]
    return points


def score(points, title):
    """How well a title fits the mood: the points of its traits, each times what that kind of trait counts."""
    return sum(points.get(trait, 0) * TRAIT_POINTS[trait[0]] for trait in traits(title))


def my_cards(user, kind, shown):
    """The titles of this kind on the account's To Watch list that can still be shown: not watched (at least one
    watch), not dropped, and not shown yet (`shown`, TMDB's numbers). Only this account's own list."""
    return list(
        Title.objects.filter(kind=kind, towatchitem__user=user, towatchitem__removed_at=None)
        .exclude(id__in=Watch.objects.filter(user=user).values('title'))
        .exclude(id__in=DroppedSeries.objects.filter(user=user).values('title'))
        .exclude(tmdb_id__in=shown)
        .order_by('tmdb_id')
    )


def _least_known(points, cards):
    """The card with the fewest traits the answers have touched yet, a tie to the lower TMDB number."""
    return min(cards, key=lambda title: (sum(1 for trait in traits(title) if trait in points), title.tmdb_id))


def _best_traits(points, kind):
    """TMDB's filters for the (up to 3) traits with the most points that TMDB can look for, best first: a genre, a
    theme (keyword) or, for movies, a director or actor (TMDB cannot look for series by person)."""
    filters = {'genre': 'with_genres', 'keyword': 'with_keywords', 'maker': 'with_people', 'cast': 'with_people'}
    if kind != 'movie':
        filters = {name: key for name, key in filters.items() if key != 'with_people'}
    liked = [
        (value * TRAIT_POINTS[name], name, number)
        for (name, number), value in points.items()
        if name in filters and value > 0
    ]
    liked.sort(key=lambda row: (-row[0], row[1], row[2]))
    return [{filters[name]: str(number)} for _, name, number in liked[:TRAITS_TRIED]]


def _found_new(user, kind, points, shown, turn=0):
    """New titles from TMDB, as TMDB's search results, taken in turn from three lists (one title from each, then again):

    1. **popular:** the most popular titles with the traits with the most points, then the most popular of all;
    2. **best rated:** the best rated titles with those traits;
    3. **trending:** what is trending on TMDB this week.

    `turn` says which list gives the first title (the number of new titles already shown, so the cards take turns too).
    Before anything has points, only "popular of all" and "trending" have titles. A list that runs out is skipped. A
    title watched, on To Watch, dropped or rated, or already shown, is left out. Each TMDB list is asked only when
    needed: this gives the titles one by one. Raises `tmdb.TmdbError`."""
    taken = suggestions._left_out(user, kind) | set(shown)
    best = _best_traits(points, kind)

    def popular():
        for query in [*best, {}]:
            yield from tmdb.discover_popular(kind, query)

    def rated():
        for query in best:
            yield from tmdb.discover_rated(kind, query)

    def trending():
        yield from tmdb.trending(kind)

    lists = [popular(), rated(), trending()]
    first = turn % len(lists)
    lists = lists[first:] + lists[:first]
    while lists:
        for found in list(lists):
            for result in found:
                if result['tmdb_id'] not in taken:
                    taken.add(result['tmdb_id'])
                    yield result
                    break
            else:
                # This list has nothing left.
                lists.remove(found)


def new_card(user, kind, points, shown, turn=0):
    """The next new title, saved with its details (design rule 6), or None when TMDB has none left. `turn` is the
    number of new titles already shown (see `_found_new`). Raises `tmdb.TmdbError`."""
    for result in _found_new(user, kind, points, shown, turn):
        return suggestions._saved_with_details(kind, result)
    return None


def _on_list(user, kind):
    """TMDB's numbers of the titles of this kind on the account's To Watch list."""
    return set(
        ToWatchItem.objects.filter(user=user, removed_at=None, title__kind=kind).values_list('title__tmdb_id', flat=True)
    )


def _shown_new(answered, on_list):
    """The answered titles that were new cards: a card from my list is still on it; a new card is not, unless it was
    added with + in the quiz."""
    return [title for title, answer in answered if answer == 'add' or title.tmdb_id not in on_list]


def next_card(user, kind, answered):
    """The next card after these answers, as `(title, is_new, problem)`: `title` is None when there is nothing left to
    show, and `problem` says when TMDB did not answer.

    A new title on its turn (`is_new_turn`), or when my list has nothing left. Else the title from my list with the
    best score (a tie to the lower TMDB number), or on every 5th card the one the quiz knows least about. When TMDB
    fails, the card comes from my list."""
    shown = [title.tmdb_id for title, _ in answered]
    points = mood(answered)
    mine = my_cards(user, kind, shown)
    problem = ''
    if is_new_turn(len(answered) + 1) or not mine:
        try:
            title = new_card(user, kind, points, shown, len(_shown_new(answered, _on_list(user, kind))))
        except tmdb.TmdbError as error:
            title, problem = None, str(error)
        if title is not None:
            return title, True, ''
    if not mine:
        return None, False, problem
    if (len(answered) + 1) % TRY_SOMETHING_ELSE_EVERY == 0:
        return _least_known(points, mine), False, problem
    return min(mine, key=lambda title: (-score(points, title), title.tmdb_id)), False, problem


def _tile(title, on_list=False):
    """A saved title shaped like a search result, with whether it is on the To Watch list."""
    return {**suggestions._tile(title), 'on_list': on_list}


def new_ideas(user, kind, answered):
    """The results: up to 5 new titles that fit the mood, as tiles (like search results, with `on_list`), and a
    problem when TMDB did not answer.

    First the new titles shown in the quiz that were not answered "not now", with a score above zero, best first (a
    tie to the lower TMDB number). The ones added with + are among them, now on the list. Then, when there are fewer
    than 5, new titles from TMDB that were not shown, from the same three lists as the new cards (`_found_new`). Titles
    from my list never come."""
    points = mood(answered)
    on_list = _on_list(user, kind)
    answers = {title.tmdb_id: answer for title, answer in answered}
    shown_new = [
        title for title in _shown_new(answered, on_list)
        if answers[title.tmdb_id] != 'no' and score(points, title) > 0
    ]
    shown_new.sort(key=lambda title: (-score(points, title), title.tmdb_id))
    ideas = [_tile(title, on_list=title.tmdb_id in on_list) for title in shown_new[:NEW_IDEAS]]
    problem = ''
    if len(ideas) < NEW_IDEAS:
        try:
            for result in _found_new(user, kind, points, [title.tmdb_id for title, _ in answered]):
                ideas.append({**result, 'on_list': False})
                if len(ideas) == NEW_IDEAS:
                    break
        except tmdb.TmdbError as error:
            problem = str(error)
    return ideas, problem
