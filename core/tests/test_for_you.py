"""The "For you" suggestions on the Search page (card #123): the taste, the score, the candidates the daily task finds,
and what the page shows.

TMDB's answers are made up. An address a test does not set up fails the test if the app asks it, so a test that sets
up fewer addresses also proves that TMDB was not asked for the rest. "Today" is fixed."""

import datetime
import os
import re

import httpx
import pytest
import time_machine
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import Client
from django.utils import timezone
from playwright.sync_api import expect

from core import taste, tmdb
from core.models import (
    Candidate,
    DroppedSeries,
    Episode,
    Profile,
    Rating,
    Title,
    ToWatchItem,
    Watch,
)
from core.suggestions import FEW_SIGNALS, NOT_FOUND_YET, find_candidates

# The browser's driver runs inside an event loop, and Django refuses database calls from there unless told it is fine.
os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')

TMDB = 'https://api.themoviedb.org/3'
DISCOVER_MOVIE = f'{TMDB}/discover/movie'
DISCOVER_TV = f'{TMDB}/discover/tv'
TRENDING_MOVIE = f'{TMDB}/trending/movie/week'
TRENDING_TV = f'{TMDB}/trending/tv/week'

NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=datetime.UTC)
TODAY = datetime.date(2026, 12, 3)
DRAMA, COMEDY, THRILLER, HORROR = 18, 35, 53, 27
THEME = 200  # a made-up TMDB keyword


@pytest.fixture(autouse=True)
def fixed_today(request):
    # A real browser needs the clock to run; nothing it checks depends on the day.
    if 'live_server' in request.fixturenames:
        yield
        return
    with time_machine.travel(NOW, tick=False):
        yield


@pytest.fixture(autouse=True)
def tmdb_key(settings):
    settings.TMDB_API_KEY = 'made-up-secret-key'


@pytest.fixture
def user(db):
    user = User.objects.create_user(username='made-up-user', password='made-up-password')
    Profile.objects.create(user=user, timezone='Europe/Lisbon')
    return user


@pytest.fixture
def other(db):
    other = User.objects.create_user(username='other-user', password='made-up-password')
    Profile.objects.create(user=other, timezone='Europe/Lisbon')
    return other


@pytest.fixture
def logged_in_client(client, user):
    client.force_login(user)
    return client


def named(*numbers):
    return [{'id': number, 'name': f'Made-up {number}'} for number in numbers]


def saved(kind, tmdb_id, genres=(), keywords=(), makers=(), cast=(), year='', details=True):
    """A title in our own database with the given traits (and its details already asked, unless `details` is False).
    No year unless given, so the decade only counts where a test says so."""
    return Title.objects.create(
        kind=kind,
        tmdb_id=tmdb_id,
        title=f'Saved {kind} {tmdb_id}',
        year=year,
        genres=named(*genres),
        keywords=named(*keywords),
        makers=named(*makers),
        cast=named(*cast),
        details_saved_at=timezone.now() if details else None,
    )


def watch(user, title):
    """A watch of a movie, or of a series' first episode."""
    if title.kind == 'movie':
        return Watch.objects.create(user=user, title=title, watched_on=TODAY)
    episode = Episode.objects.create(
        title=title, tmdb_id=title.tmdb_id * 100, season_number=1, episode_number=1, air_date=datetime.date(2020, 1, 1)
    )
    return Watch.objects.create(user=user, title=title, episode=episode, watched_on=TODAY)


def rate(user, title, stars):
    Rating.objects.update_or_create(user=user, title=title, defaults={'stars': stars})


def five_dramas(user, kind='movie', start=1):
    """Enough signals for For you: five titles watched, each a drama with the same theme and nothing else in common."""
    return [watch(user, alike(kind, number)).title for number in range(start, start + 5)]


def alike(kind, tmdb_id, **more):
    """A drama with the theme of `five_dramas`: a real link (the theme) with each of them, 2 points each."""
    return saved(kind, tmdb_id, genres=[DRAMA], keywords=[THEME], **more)


def candidates(user, *titles):
    for title in titles:
        Candidate.objects.create(user=user, title=title)


def get_suggestions(client):
    return client.get('/search/suggestions/').content.decode()


def tile_ids(html, kind):
    return [int(number) for number in re.findall(rf'class="tile" href="/{kind}/(\d+)/"', html)]


def shown(page, kind):
    return tile_ids(re.sub(r'<template>.*?</template>', '', page, flags=re.DOTALL), kind)


def spares(page, kind):
    return tile_ids(''.join(re.findall(r'<template>(.*?)</template>', page, flags=re.DOTALL)), kind)


def no_series(respx_mock):
    """The series block of an account with no series: trending, here empty."""
    return respx_mock.get(TRENDING_TV).respond(json={'results': []})


# The taste: what counts, and how much.


def test_what_i_did_with_a_title_gives_its_weight(user, other):
    on_list = saved('movie', 1)
    ToWatchItem.objects.create(user=user, title=on_list)
    watch(user, saved('movie', 2))
    loved = saved('movie', 3)
    watch(user, loved)
    rate(user, loved, 5)
    hated = saved('movie', 4)
    watch(user, hated)
    rate(user, hated, 1)
    so_so = saved('movie', 5)
    ToWatchItem.objects.create(user=user, title=so_so)
    rate(user, so_so, 3)
    noted = saved('movie', 6)
    watch(user, noted)
    Rating.objects.create(user=user, title=noted, note='Only a note, no stars.')
    # These say nothing: taken off To Watch by hand (even rated), another account's watch, a series (another kind).
    taken_off = saved('movie', 7)
    ToWatchItem.objects.create(user=user, title=taken_off, removed_at=timezone.now())
    rate(user, taken_off, 5)
    watch(other, saved('movie', 8))
    watch(user, saved('series', 9))

    weights = {signal.title.tmdb_id: signal.weight for signal in taste.signals(user, 'movie', TODAY)}

    # A rating wins over a watch or To Watch; a note without stars does not.
    assert weights == {1: 0.5, 2: 1, 3: 3, 4: -3, 5: 0, 6: 1}


def test_stars_on_a_title_on_none_of_my_lists_do_not_count(user):
    # Rated, but never watched, never on To Watch and never dropped (like a series rated by mistake).
    rate(user, saved('series', 1, genres=[DRAMA]), 5)
    rate(user, saved('movie', 2, genres=[DRAMA]), 1)
    dropped = saved('series', 3)
    DroppedSeries.objects.create(user=user, title=dropped)
    rate(user, dropped, 4)

    # A dropped series is on my Dropped list, so its stars count (they win over dropping).
    assert {signal.title.tmdb_id: signal.weight for signal in taste.signals(user, 'series', TODAY)} == {3: 2}
    assert taste.signals(user, 'movie', TODAY) == []


def dropped_after(user, tmdb_id, watched_of_ten):
    """A series with 10 aired episodes, `watched_of_ten` of them watched, then dropped."""
    series = saved('series', tmdb_id)
    for number in range(1, 11):
        episode = Episode.objects.create(
            title=series, tmdb_id=tmdb_id * 100 + number, season_number=1, episode_number=number,
            air_date=datetime.date(2020, 1, number),
        )
        if number <= watched_of_ten:
            Watch.objects.create(user=user, title=series, episode=episode, watched_on=TODAY)
    # Not aired yet on the fixed today: it does not count.
    Episode.objects.create(
        title=series, tmdb_id=tmdb_id * 100 + 11, season_number=1, episode_number=11, air_date=TODAY + datetime.timedelta(days=1)
    )
    DroppedSeries.objects.create(user=user, title=series)
    return series


def test_a_series_dropped_early_counts_more_against_than_one_dropped_late(user):
    dropped_after(user, 1, 0)
    dropped_after(user, 2, 1)
    dropped_after(user, 3, 10)
    rated = dropped_after(user, 4, 2)
    rate(user, rated, 4)

    weights = {signal.title.tmdb_id: signal.weight for signal in taste.signals(user, 'series', TODAY)}

    # From -3 with nothing watched to -1 with every aired episode watched. A rating wins over dropping.
    assert weights == {1: -3, 2: pytest.approx(-2.8), 3: -1, 4: 2}


def test_the_score_counts_what_a_candidate_shares_with_my_titles(db):
    mine = saved('movie', 1, genres=[DRAMA, COMEDY], keywords=[200], makers=[100], cast=[300, 301], year='1994')
    candidate = saved('movie', 2, genres=[DRAMA], keywords=[200, 201], makers=[100], cast=[301], year='1999')
    stranger = saved('movie', 3, genres=[HORROR], year='2020')

    # Director 3, one actor 1.5, one keyword 1, one genre 1, the 1990s 0.5. The country is not compared.
    assert taste.similarity(taste.traits(mine), taste.traits(candidate)) == 7
    assert taste.similarity(taste.traits(mine), taste.traits(stranger)) == 0
    loved = taste.Signal(mine, 3, '5 stars')
    # Up to three shared things are named, the people first.
    reason = {'before': 'Made-up 100, Made-up 301 and Made-up 200, like', 'name': 'Saved movie 1', 'after': '(5 stars)'}
    assert taste.ranked([loved], [stranger, candidate]) == [(candidate, 21, reason)]
    # Disliked, the same title pushes the candidate out: only a score above zero is kept.
    assert taste.ranked([taste.Signal(mine, -3)], [candidate]) == []


def test_a_genre_or_a_decade_alone_is_not_enough(db):
    mine = saved('movie', 1, genres=[DRAMA, COMEDY], keywords=[200], year='1994')
    same_genres = saved('movie', 2, genres=[DRAMA, COMEDY], year='1999')
    a_theme_too = saved('movie', 3, genres=[DRAMA], keywords=[200])
    liked = taste.Signal(mine, 3, '5 stars')

    # Two genres and the decade score 2.5, but nothing real links them. The theme does.
    assert [title for title, *_ in taste.ranked([liked], [same_genres, a_theme_too])] == [a_theme_too]


def test_where_a_title_came_from_is_not_a_theme(db):
    origin = [
        {'id': 818, 'name': 'based on novel or book'},
        {'id': 9717, 'name': 'based on comic'},
        {'id': 9663, 'name': 'sequel'},
        {'id': 179431, 'name': 'duringcreditsstinger'},
        {'id': 179430, 'name': 'aftercreditsstinger'},
    ]
    mine = saved('series', 1, genres=[DRAMA])
    mine.keywords = [*origin, {'id': 12554, 'name': 'dragon'}]
    mine.save()
    only_origin = saved('series', 2, genres=[DRAMA])
    only_origin.keywords = origin
    only_origin.save()
    a_dragon = saved('series', 3)
    a_dragon.keywords = [{'id': 12554, 'name': 'dragon'}]
    a_dragon.save()
    liked = taste.Signal(mine, 3, '5 stars')

    # Sharing only where they came from (and a genre) is no real link; a dragon is.
    assert taste.traits(only_origin) == {('genre', DRAMA)}
    ranked = taste.ranked([liked], [only_origin, a_dragon])
    assert [title for title, *_ in ranked] == [a_dragon]
    assert ranked[0][2]['before'] == 'Dragon, like'


def test_the_reason_names_what_is_shared(db):
    mine = saved('series', 1, genres=[DRAMA], keywords=[200], year='2011')
    mine.keywords = [{'id': 200, 'name': 'dragon'}, {'id': 201, 'name': 'kingdom'}]
    mine.title = 'Game of Thrones'
    mine.save()
    candidate = saved('series', 2, genres=[DRAMA], keywords=[200, 201], year='2015')
    one_theme = saved('series', 3, keywords=[201])
    liked = taste.Signal(mine, 3, '5 stars')

    reasons = {title.tmdb_id: reason for title, _, reason in taste.ranked([liked], [candidate, one_theme])}

    assert reasons[2] == {'before': 'Dragon, kingdom and Made-up 18, like', 'name': 'Game of Thrones', 'after': '(5 stars)'}
    assert reasons[3]['before'] == 'Kingdom, like'
    assert taste.shared_words(mine, {('genre', DRAMA), ('decade', 2010)}) == 'Made-up 18 and the 2010s'


# The page.


def test_my_candidates_are_shown_best_first_with_the_reason(logged_in_client, user, respx_mock):
    five_dramas(user)
    nolan = saved('movie', 6, makers=[100])
    watch(user, nolan)
    rate(user, nolan, 5)
    by_nolan = saved('movie', 50, makers=[100])
    a_drama = alike('movie', 51)
    only_the_genre = saved('movie', 52, genres=[DRAMA])
    candidates(user, a_drama, only_the_genre, by_nolan)
    no_series(respx_mock)
    # Fewer than 10: popular titles top them up. Movie 50 is already shown, so it is not repeated.
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [{'id': 50, 'title': 'x'}, {'id': 60, 'title': 'Popular'}]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})

    page = get_suggestions(logged_in_client)

    # 51 scores 10 (drama and the theme of five watched films), 50 scores 9 (the director of a 5-star film), 52 has
    # only the genre in common: no real link.
    assert shown(page, 'movie') == [51, 50, 60]
    assert 'Movies for you' in page
    assert 'Made-up 100, like <em>Saved movie 6</em> (5 stars)' in page
    assert 'Made-up 200 and Made-up 18, like <em>Saved movie 1</em> (watched)' in page
    assert 'Popular in your genres' in page
    assert FEW_SIGNALS not in page
    # No series at all: that block is empty, so it has no heading, as before.
    assert 'Series for you' not in page
    assert 'Suggested series' not in page


def test_five_for_me_then_five_popular_and_the_rest_are_spares(logged_in_client, user, respx_mock):
    five_dramas(user)
    candidates(user, *[alike('movie', number) for number in range(50, 63)])
    no_series(respx_mock)
    # Popular in my genres. Film 50 is mine already, so it is not repeated. Twelve are enough: trending is not asked.
    popular = [{'id': number, 'title': f'Popular {number}'} for number in (50, *range(70, 81))]
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': popular})

    page = get_suggestions(logged_in_client)

    # All of mine tie: the lower TMDB number first. Then five popular ones.
    assert shown(page, 'movie') == [*range(50, 55), *range(70, 75)]
    assert page.count('Popular in your genres') == 11  # five shown, six spares
    # The spares: the rest of mine first, then the rest of the popular ones.
    assert spares(page, 'movie') == [*range(55, 63), *range(75, 81)]


def test_tmdb_failing_gives_ten_of_mine(logged_in_client, user, respx_mock):
    five_dramas(user)
    candidates(user, *[alike('movie', number) for number in range(50, 63)])
    no_series(respx_mock)
    respx_mock.get(DISCOVER_MOVIE).respond(500)

    page = get_suggestions(logged_in_client)

    assert shown(page, 'movie') == list(range(50, 60))
    assert spares(page, 'movie') == [60, 61, 62]
    assert 'TMDB answered' not in page


def test_with_one_popular_title_nine_are_mine(logged_in_client, user, respx_mock):
    five_dramas(user)
    candidates(user, *[alike('movie', number) for number in range(50, 63)])
    no_series(respx_mock)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [{'id': 70, 'title': 'Popular'}]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})

    assert shown(get_suggestions(logged_in_client), 'movie') == [*range(50, 59), 70]


def test_a_rating_moves_similar_titles_up_or_down(logged_in_client, user, respx_mock):
    five_dramas(user)
    nolan = saved('movie', 6, makers=[100], cast=[300])
    watch(user, nolan)
    by_nolan = saved('movie', 50, makers=[100], cast=[300])
    a_drama = alike('movie', 51)
    candidates(user, by_nolan, a_drama)
    respx_mock.get(TRENDING_TV).respond(json={'results': []})
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})

    # Watched only: the director and the actor count 4.5, the five dramas 10. Then 13.5, then -13.5.
    assert shown(get_suggestions(logged_in_client), 'movie') == [51, 50]
    rate(user, nolan, 5)
    assert shown(get_suggestions(logged_in_client), 'movie') == [50, 51]
    rate(user, nolan, 1)
    assert shown(get_suggestions(logged_in_client), 'movie') == [51]


def test_a_dropped_series_pushes_similar_series_down(logged_in_client, user, respx_mock):
    five_dramas(user, kind='series')
    # Ten aired episodes, one watched: dropped now, it counts -2.8.
    gave_up = dropped_after(user, 60, 1)
    DroppedSeries.objects.filter(title=gave_up).delete()
    gave_up.makers = named(300)
    gave_up.cast = named(301)
    gave_up.save()
    same_creator = alike('series', 70, makers=[300], cast=[301])
    a_drama = alike('series', 71)
    candidates(user, same_creator, a_drama)
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    respx_mock.get(DISCOVER_TV).respond(json={'results': []})
    respx_mock.get(TRENDING_TV).respond(json={'results': []})

    # Watching it: the creator and the actor count 4.5, the five dramas 10. Dropped: -12.6.
    assert shown(get_suggestions(logged_in_client), 'series') == [70, 71]
    DroppedSeries.objects.create(user=user, title=gave_up)
    assert shown(get_suggestions(logged_in_client), 'series') == [71]
    # Bringing it back puts the order back.
    DroppedSeries.objects.filter(user=user, title=gave_up).delete()
    assert shown(get_suggestions(logged_in_client), 'series') == [70, 71]


def test_nothing_watched_listed_dropped_or_rated_is_suggested(logged_in_client, user, other, respx_mock):
    five_dramas(user)
    five_dramas(user, kind='series', start=11)
    on_list, rated_only, fine = (alike('movie', number) for number in (50, 51, 52))
    ToWatchItem.objects.create(user=user, title=on_list)
    Rating.objects.create(user=user, title=rated_only, note='Seen it at a friend’s.')
    watched_by_other = alike('movie', 53)
    watch(other, watched_by_other)
    dropped = alike('series', 60)
    DroppedSeries.objects.create(user=user, title=dropped)
    fine_series = alike('series', 61)
    my_own = Title.objects.filter(tmdb_id__in=[1, 11])
    candidates(user, on_list, rated_only, fine, watched_by_other, dropped, fine_series, *my_own)
    for url in (DISCOVER_MOVIE, DISCOVER_TV, TRENDING_MOVIE, TRENDING_TV):
        respx_mock.get(url).respond(json={'results': []})

    page = get_suggestions(logged_in_client)

    # Another account's watch is not mine.
    assert shown(page, 'movie') == [52, 53]
    assert shown(page, 'series') == [61]


def test_another_accounts_data_never_counts(logged_in_client, user, other, respx_mock):
    five_dramas(user)
    by_nolan = saved('movie', 50, makers=[100])
    a_drama = alike('movie', 51)
    candidates(user, a_drama)
    # The other account loves Nolan and has its own candidates: neither reaches my list.
    nolan = saved('movie', 6, makers=[100])
    watch(other, nolan)
    rate(other, nolan, 5)
    candidates(other, by_nolan)
    no_series(respx_mock)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})

    assert shown(get_suggestions(logged_in_client), 'movie') == [51]
    assert [signal.title for signal in taste.signals(user, 'movie', TODAY)] == list(Title.objects.filter(tmdb_id__in=range(1, 6)))


def test_a_new_account_gets_the_popular_suggestions_and_a_note(logged_in_client, user, respx_mock):
    # Four signals are too few, even with candidates waiting.
    for number in range(1, 5):
        watch(user, saved('movie', number, genres=[DRAMA]))
    candidates(user, saved('movie', 50, genres=[DRAMA]))
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [{'id': 60, 'title': 'Popular'}]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': [{'id': 61, 'title': 'Trending'}]})
    no_series(respx_mock)

    page = get_suggestions(logged_in_client)

    assert shown(page, 'movie') == [60, 61]
    assert 'Suggested movies' in page
    assert 'Movies for you' not in page
    assert page.count(FEW_SIGNALS) == 1  # the series block has no tiles, so no note either
    assert 'Popular in your genres' in page
    assert 'Trending this week' in page


def test_before_the_first_daily_update_the_note_says_so(logged_in_client, user, respx_mock):
    five_dramas(user)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [{'id': 60, 'title': 'Popular'}]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    no_series(respx_mock)

    page = get_suggestions(logged_in_client)

    assert shown(page, 'movie') == [60]
    assert NOT_FOUND_YET in page
    assert 'Suggested movies' in page


def test_tmdb_failing_on_the_top_up_still_shows_mine(logged_in_client, user, respx_mock):
    five_dramas(user)
    candidates(user, alike('movie', 50))
    respx_mock.get(DISCOVER_MOVIE).respond(500)
    respx_mock.get(TRENDING_TV).respond(500)

    page = get_suggestions(logged_in_client)

    assert shown(page, 'movie') == [50]
    assert 'Movies for you' in page
    # The series block has only popular titles to show, so it shows the message.
    assert 'TMDB answered with an error (code 500)' in page


def test_showing_the_suggestions_changes_no_data(logged_in_client, user, respx_mock):
    five_dramas(user)
    candidates(user, alike('movie', 50))
    no_series(respx_mock)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [{'id': 60, 'title': 'Popular'}]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    counts = [model.objects.count() for model in (Title, Candidate, Watch, ToWatchItem, Rating, DroppedSeries)]

    get_suggestions(logged_in_client)

    assert [model.objects.count() for model in (Title, Candidate, Watch, ToWatchItem, Rating, DroppedSeries)] == counts


# The daily task: the candidates from TMDB.


def movie_details(number, genres=(), keywords=(), directors=(), cast=(), popularity=1.0):
    return {
        'id': number,
        'title': f'Made-up Movie {number}',
        'release_date': '1999-05-01',
        'poster_path': f'/movie-{number}.jpg',
        'overview': 'A made-up film.',
        'runtime': 100,
        'popularity': popularity,
        'genres': named(*genres),
        'keywords': {'keywords': named(*keywords)},
        'credits': {
            'cast': [{**person, 'order': order} for order, person in enumerate(named(*cast))],
            'crew': [{**person, 'job': 'Director'} for person in named(*directors)] + [{'id': 999, 'name': 'W', 'job': 'Writer'}],
        },
        'production_countries': [{'iso_3166_1': 'US'}],
    }


def without_key(call):
    return {name: value for name, value in call.request.url.params.items() if name != 'api_key'}


def details_route(respx_mock, kind, by_id):
    """TMDB's own page of each title, from `by_id` (TMDB id -> answer)."""
    path = 'movie' if kind == 'movie' else 'tv'

    def answer(request):
        return httpx.Response(200, json=by_id[int(request.url.path.rsplit('/', 1)[1])])

    return respx_mock.get(host='api.themoviedb.org', path__regex=rf'^/3/{path}/\d+$').mock(side_effect=answer)


def test_tmdb_details_of_a_movie_and_a_series(respx_mock, settings):
    details_route(respx_mock, 'movie', {7: movie_details(7, [DRAMA], [200], [100], [301, 302, 303, 304, 305, 306])})
    series = {
        'id': 8, 'name': 'Made-up Series', 'first_air_date': '2017-12-01', 'genres': named(DRAMA),
        'keywords': {'results': named(201)}, 'created_by': named(110), 'origin_country': ['DE'],
        'credits': {'cast': [{'id': 401, 'name': 'B', 'order': 1}, {'id': 400, 'name': 'A', 'order': 0}]},
    }
    details_route(respx_mock, 'series', {8: series})

    movie = tmdb.get_details('movie', 7)
    show = tmdb.get_details('series', 8)

    assert (movie['keywords'], movie['makers']) == (named(200), named(100))
    assert 'countries' not in movie
    assert [person['id'] for person in movie['cast']] == [301, 302, 303, 304, 305]  # the first five
    assert movie['title'] == 'Made-up Movie 7' and movie['runtime'] == 100
    assert (show['keywords'], show['makers']) == (named(201), named(110))
    assert show['cast'] == [{'id': 400, 'name': 'A'}, {'id': 401, 'name': 'B'}]  # in TMDB's order
    assert respx_mock.calls.last.request.url.params['append_to_response'] == 'keywords,credits'


def test_the_daily_task_finds_and_saves_my_candidates(user, respx_mock):
    # My own films are saved without their details: they are asked once.
    for number in range(1, 6):
        watch(user, saved('movie', number, details=False))
    rate(user, Title.objects.get(tmdb_id=1), 5)
    saved('movie', 51, details=False)  # saved by someone, without details
    ready = saved('movie', 52, genres=[DRAMA])  # saved with details already
    old = saved('movie', 99)
    candidates(user, old)
    details = {
        1: movie_details(1, [DRAMA], [200], [100], [300]),
        2: movie_details(2, [DRAMA], [200], [100]),
        3: movie_details(3, [DRAMA, COMEDY], [200]),
        4: movie_details(4, [THRILLER], [201]),
        5: movie_details(5, [HORROR], [202]),
        50: movie_details(50, [DRAMA], [200], [100]),
        51: movie_details(51, [COMEDY], [201]),
    }
    detail_calls = details_route(respx_mock, 'movie', details)
    found = [{'id': number, 'title': f'Found {number}'} for number in (50, 1, 51, 52)]
    discover = respx_mock.get(DISCOVER_MOVIE).respond(json={'results': found})

    assert find_candidates(user, 'movie', TODAY) == 3

    asked = [without_key(call) for call in discover.calls]
    rated = {'sort_by': 'vote_average.desc', 'vote_count.gte': '200'}
    # Weights: film 1 counts 3 (5 stars), the others 1. Drama 5, keyword 200 5, director 100 4, actor 300 3; the
    # other genres and keywords 1 each, so the lower number goes first.
    assert asked == [
        {'with_genres': f'{DRAMA}|{HORROR}|{COMEDY}', **rated},
        {'with_keywords': '200|201|202', **rated},
        {'with_people': '100|300', **rated},
    ]
    # The details of my five films, of the new film 50 and of film 51; not of film 52.
    assert sorted(int(call.request.url.path.rsplit('/', 1)[1]) for call in detail_calls.calls) == [1, 2, 3, 4, 5, 50, 51]
    # I watched film 1, so it is not a candidate. Yesterday's are gone.
    assert sorted(Candidate.objects.filter(user=user).values_list('title__tmdb_id', flat=True)) == [50, 51, 52]
    new = Title.objects.get(kind='movie', tmdb_id=50)
    assert (new.title, new.year, new.runtime, new.makers, new.keywords) == ('Made-up Movie 50', '1999', 100, named(100), named(200))
    assert Title.objects.get(tmdb_id=51).keywords == named(201)
    assert ready.id in Candidate.objects.values_list('title', flat=True)

    # The next day nothing is asked twice.
    find_candidates(user, 'movie', TODAY)
    assert len(detail_calls.calls) == 7


def test_the_daily_task_never_looks_at_popularity(user, respx_mock):
    five_dramas(user)
    candidates_by_popularity = {}
    for popularity in ((1, 1000, 5), (1000, 1, 5)):
        found = [{'id': number, 'title': 'x', 'popularity': value} for number, value in zip((50, 51, 52), popularity, strict=True)]
        details = {
            number: movie_details(number, [DRAMA], [THEME], popularity=value) for number, value in zip((50, 51, 52), popularity, strict=True)
        }
        respx_mock.get(DISCOVER_MOVIE).respond(json={'results': found})
        details_route(respx_mock, 'movie', details)
        Title.objects.filter(tmdb_id__in=(50, 51, 52)).delete()
        find_candidates(user, 'movie', TODAY)
        mine = Title.objects.filter(candidate__user=user)
        order = [title.tmdb_id for title, *_ in taste.ranked(taste.signals(user, 'movie', TODAY), mine)]
        candidates_by_popularity[popularity] = order
        assert respx_mock.calls.last.request.url.params.get('sort_by') != 'popularity.desc'

    assert candidates_by_popularity[(1, 1000, 5)] == candidates_by_popularity[(1000, 1, 5)] == [50, 51, 52]


def test_series_are_not_looked_for_by_person(user, respx_mock):
    for number in range(1, 6):
        watch(user, saved('series', number, genres=[DRAMA], makers=[110], cast=[400]))
    discover = respx_mock.get(DISCOVER_TV).respond(json={'results': []})

    assert find_candidates(user, 'series', TODAY) == 0

    assert [without_key(call) for call in discover.calls] == [
        {'with_genres': str(DRAMA), 'sort_by': 'vote_average.desc', 'vote_count.gte': '100'}
    ]


def test_too_few_signals_ask_nothing(user, respx_mock):
    for number in range(1, 5):
        watch(user, saved('movie', number, details=False))
    candidates(user, saved('movie', 99))

    # No address is set up: asking TMDB anything would fail the test.
    assert find_candidates(user, 'movie', TODAY) is None
    assert Candidate.objects.filter(user=user).count() == 1


def test_tmdb_failing_keeps_yesterdays_candidates(user, respx_mock):
    five_dramas(user)
    candidates(user, saved('movie', 99))
    respx_mock.get(DISCOVER_MOVIE).respond(500)

    with pytest.raises(tmdb.TmdbError):
        find_candidates(user, 'movie', TODAY)

    assert list(Candidate.objects.values_list('title__tmdb_id', flat=True)) == [99]


def test_the_command_runs_for_every_account_and_says_what_failed(user, other, respx_mock, capsys):
    five_dramas(user)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})

    call_command('refresh_suggestions')
    out = capsys.readouterr().out
    assert 'made-up-user: 0 movie candidates.' in out
    assert 'made-up-user: too few series signals yet, skipped.' in out
    assert 'other-user: too few movie signals yet, skipped.' in out

    respx_mock.get(DISCOVER_MOVIE).respond(500)
    with pytest.raises(CommandError, match='1 list could not be refreshed'):
        call_command('refresh_suggestions')
    assert 'Could not find movie suggestions for made-up-user' in capsys.readouterr().err


def test_a_suggestion_added_to_to_watch_leaves_and_comes_back_when_removed(user, respx_mock):
    # Removing it from To Watch (the way back after adding) brings the suggestion back as it was.
    five_dramas(user)
    details_route(respx_mock, 'movie', {50: movie_details(50, [DRAMA])})  # adding a film asks for its release dates
    candidates(user, alike('movie', 50), alike('movie', 51))
    no_series(respx_mock)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    client = Client()
    client.force_login(user)
    assert shown(get_suggestions(client), 'movie') == [50, 51]

    client.post('/to-watch/add/', {'kind': 'movie', 'tmdb_id': 50, 'next': '/search/'})
    assert shown(get_suggestions(client), 'movie') == [51]

    client.post('/to-watch/remove/', {'kind': 'movie', 'tmdb_id': 50, 'next': '/search/'})
    assert shown(get_suggestions(client), 'movie') == [50, 51]


# In a real browser.


def test_on_a_phone_each_tile_says_why_and_the_tiles_stay_the_same_size(live_server, page, user, respx_mock):
    five_dramas(user)
    loved = saved('movie', 6, makers=[100])
    loved.title = 'A film with a rather long name to make the reason wrap'
    loved.save()
    watch(user, loved)
    rate(user, loved, 5)
    candidates(user, alike('movie', 50, makers=[100]), *[alike('movie', number) for number in range(51, 60)])
    no_series(respx_mock)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [{'id': 70, 'title': 'Popular 70'}, {'id': 71, 'title': 'Popular 71'}]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    page.route('https://image.tmdb.org/**', lambda route: route.abort())
    page.set_viewport_size({'width': 360, 'height': 800})
    page.goto(live_server.url)
    page.get_by_label('Username').fill('made-up-user')
    page.get_by_label('Password').fill('made-up-password')
    page.get_by_role('button', name='Log in').click()
    page.goto(live_server.url + '/search/')

    expect(page.get_by_role('heading', name='Movies for you')).to_be_visible()
    expect(page.locator('.suggestions .tile')).to_have_count(10)
    reasons = page.locator('.suggestions .tile-reason')
    expect(reasons.first).to_contain_text('Made-up 100, like A film with a rather long name')
    expect(reasons.nth(1)).to_have_text('Made-up 200 and Made-up 18, like Saved movie 1 (watched)')
    expect(reasons.nth(8)).to_have_text('Popular in your genres')
    # The long reason is cut at two lines, and every tile is as high as the others.
    heights = {round(box['height']) for box in (tile.bounding_box() for tile in page.locator('.suggestions .tile').all())}
    assert len(heights) == 1
    line = float(reasons.first.evaluate('element => parseFloat(getComputedStyle(element).lineHeight)'))
    assert reasons.first.bounding_box()['height'] <= 2 * line + 1
    assert page.evaluate('document.documentElement.scrollWidth') <= 360
