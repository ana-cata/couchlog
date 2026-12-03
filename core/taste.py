"""An account's taste, and how closely a title matches it: the heart of the "For you" suggestions (card #123).

There is no web page and no TMDB here: everything is read from our own database, so it is easy to test and the mood
quiz can reuse it. Popularity is never part of it.

- A **signal** is one of the account's titles with a weight: what the account did with it says how much it liked it
  (`signals`). Rated high counts for, rated low against, dropped early against.
- A title's **traits** are what it is made of: its genres, keywords (TMDB's themes), director or creator, main actors,
  decade and country (`traits`). Some count more than others (`TRAIT_POINTS`).
- A candidate's **score** adds up, for each signal, the points of the traits they share times the signal's weight. The
  signal that added the most is the reason given for the suggestion (`ranked`).
"""

from dataclasses import dataclass

from .episodes import progress_by_series
from .models import DroppedSeries, Rating, Title, ToWatchItem, Watch

# How much one shared trait counts. A director or creator says the most, a decade or a country the least.
TRAIT_POINTS = {'maker': 3, 'cast': 1.5, 'keyword': 1, 'genre': 1, 'decade': 0.5, 'country': 0.5}

# How much each thing the account did counts. A rating wins over the rest, then dropping, then watching, then To Watch.
STAR_WEIGHTS = {5: 3, 4: 2, 3: 0, 2: -2, 1: -3}
DROPPED_AT_THE_END = -1  # dropped with every aired episode watched
DROPPED_AT_THE_START = -3  # dropped with none watched
WATCHED = 1  # a movie watched, or a series with at least one episode watched
TO_WATCH = 0.5


@dataclass
class Signal:
    """One of the account's titles and how much it counts. `before` and `after` are the words around the title's name
    when it is the reason for a suggestion, like "Because you gave" *Dark* "5 stars"."""

    title: Title
    weight: float
    before: str = ''
    after: str = ''

    @property
    def reason(self):
        return {'before': self.before, 'name': self.title.title, 'after': self.after}


def traits(title):
    """What a title is made of, as a set of pairs like ('genre', 18), ('maker', 1223786), ('decade', 1990) or
    ('country', 'US'). Movies and series are compared only with their own kind, so TMDB's numbers never mix."""
    found = {('genre', genre['id']) for genre in title.genres}
    found |= {('keyword', keyword['id']) for keyword in title.keywords}
    found |= {('maker', person['id']) for person in title.makers}
    found |= {('cast', person['id']) for person in title.cast}
    found |= {('country', code) for code in title.countries}
    if title.year[:3].isdigit():
        found.add(('decade', int(title.year[:3]) * 10))
    return found


def similarity(traits_a, traits_b):
    """How much two titles have in common: the points of the traits they share."""
    return sum(TRAIT_POINTS[name] for name, _ in traits_a & traits_b)


def signals(user, kind, today):
    """The account's titles of this kind that say something about its taste, each with its weight.

    Only the titles on one of the account's lists count: watched (at least one watch), on To Watch, or dropped. Stars
    on any other title are left out.

    One signal per title, from the strongest thing the account did with it: its stars (`STAR_WEIGHTS`), else dropping
    it (`DROPPED_AT_THE_START` with nothing watched, up to `DROPPED_AT_THE_END` with every aired episode watched, by
    `today`, the account's own day), else watching it, else having it on To Watch. A note without stars says nothing.
    Only this account's own rows count.
    """
    by_title = {}
    for item in ToWatchItem.objects.filter(user=user, removed_at=None, title__kind=kind).select_related('title'):
        by_title[item.title_id] = Signal(item.title, TO_WATCH, 'Because', 'is on your To Watch list')
    watched = Title.objects.filter(kind=kind, id__in=Watch.objects.filter(user=user).values('title'))
    for title in watched:
        by_title[title.id] = Signal(title, WATCHED, 'Because you watched')
    dropped = list(Title.objects.filter(kind=kind, id__in=DroppedSeries.objects.filter(user=user).values('title')))
    progress = progress_by_series(user, [title.id for title in dropped], today)
    for title in dropped:
        seen, aired = progress.get(title.id, (0, 0))
        unseen = 1 - seen / aired if aired else 1
        weight = DROPPED_AT_THE_END + (DROPPED_AT_THE_START - DROPPED_AT_THE_END) * unseen
        by_title[title.id] = Signal(title, weight)
    rated = Rating.objects.filter(user=user, title__kind=kind, stars__isnull=False).select_related('title')
    for rating in rated:
        if rating.title_id not in by_title:
            # Only a title on one of my lists (watched, To Watch or dropped) counts: stars on a title I never watched
            # or listed say nothing about my taste (my decision on review of card #123).
            continue
        stars = f'{rating.stars} star{"" if rating.stars == 1 else "s"}'
        by_title[rating.title_id] = Signal(rating.title, STAR_WEIGHTS[rating.stars], 'Because you gave', stars)
    return list(by_title.values())


def profile(taste):
    """The account's taste as one table: each trait of its titles, with the weights of the titles that have it added
    up. A trait liked often is high, one disliked is below zero. `taste` is a list of signals."""
    weights = {}
    for signal in taste:
        for trait in traits(signal.title):
            weights[trait] = weights.get(trait, 0) + signal.weight
    return weights


def ranked(taste, candidates):
    """The candidates that match the taste (a list of signals), best first, as [(title, score, reason)].

    A candidate scores, for each signal, the points they share times the signal's weight. Only a score above zero is
    kept, and its reason is the signal that added the most. On a tie the lower TMDB number goes first, so the order
    never depends on anything else (and never on popularity).
    """
    taste = [(signal, traits(signal.title)) for signal in taste if signal.weight]
    found = []
    for candidate in candidates:
        its_traits = traits(candidate)
        score, best, best_part = 0, None, 0
        for signal, signal_traits in taste:
            part = signal.weight * similarity(signal_traits, its_traits)
            score += part
            if part > best_part:
                best, best_part = signal, part
        if score > 0 and best is not None:
            found.append((candidate, score, best.reason))
    found.sort(key=lambda row: (-row[1], row[0].tmdb_id))
    return found
