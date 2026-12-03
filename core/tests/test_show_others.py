"""↻ "Show others" on the Search page's suggestions (card #139): the titles on screen go to the end of the line, the
next ones show, and Undo brings back the ones that were on screen.

TMDB's answers are made up. An address a test does not set up fails the test if the app asks it. "Today" is fixed,
and a test moves the clock on by hand between two presses."""

import datetime
import os
import re

import pytest
import time_machine
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone
from playwright.sync_api import expect

from core.models import Candidate, Profile, SentAway, Title, Watch

# The browser's driver runs inside an event loop, and Django refuses database calls from there unless told it is fine.
os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')

TMDB = 'https://api.themoviedb.org/3'
DISCOVER_MOVIE = f'{TMDB}/discover/movie'
TRENDING_MOVIE = f'{TMDB}/trending/movie/week'
TRENDING_TV = f'{TMDB}/trending/tv/week'

NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=datetime.UTC)
TODAY = datetime.date(2026, 12, 3)
DRAMA, THEME = 18, 200  # a TMDB genre, and a made-up TMDB keyword

SHOW_OTHERS = '/search/suggestions/show-others/'
UNDO = '/search/suggestions/show-others/undo/'
HTMX = {'HX-Request': 'true'}


@pytest.fixture
def clock(request):
    """The fixed "today", which a test moves on with `clock.shift(seconds)`. A real browser needs the clock to run."""
    if 'live_server' in request.fixturenames:
        yield None
        return
    with time_machine.travel(NOW, tick=False) as traveller:
        yield traveller


@pytest.fixture(autouse=True)
def tmdb_key(settings, clock):
    settings.TMDB_API_KEY = 'made-up-secret-key'


def account(username):
    user = User.objects.create_user(username=username, password='made-up-password')
    Profile.objects.create(user=user, timezone='Europe/Lisbon')
    return user


@pytest.fixture
def user(db):
    return account('made-up-user')


@pytest.fixture
def other(db):
    return account('other-user')


@pytest.fixture
def client_of(user):
    client = Client()
    client.force_login(user)
    return client


def movie(number):
    return {'id': number, 'title': f'Made-up Movie {number}', 'release_date': '2000-01-01', 'poster_path': ''}


def show(number):
    return {'id': number, 'name': f'Made-up Series {number}', 'first_air_date': '2010-01-01', 'poster_path': ''}


def trending(respx_mock, movies=(), series=()):
    """TMDB's trending lists: what a new account (too few ratings) is suggested."""
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': [movie(number) for number in movies]})
    respx_mock.get(TRENDING_TV).respond(json={'results': [show(number) for number in series]})


def for_you(user, mine, popular, respx_mock):
    """An account with enough signals, `mine` as its candidates (all alike, so the lower number first) and `popular` as
    the popular movies in its genres."""
    for number in range(1, 6):
        watched = Title.objects.create(
            kind='movie', tmdb_id=number, title=f'Watched {number}', genres=[{'id': DRAMA, 'name': 'Drama'}],
            keywords=[{'id': THEME, 'name': 'theme'}], details_saved_at=timezone.now(),
        )
        Watch.objects.create(user=user, title=watched, watched_on=TODAY)
    for number in mine:
        candidate(user, number)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [movie(number) for number in popular]})
    respx_mock.get(TRENDING_TV).respond(json={'results': []})


def candidate(user, number):
    title, _ = Title.objects.get_or_create(
        kind='movie', tmdb_id=number, defaults={
            'title': f'Made-up Movie {number}', 'genres': [{'id': DRAMA, 'name': 'Drama'}],
            'keywords': [{'id': THEME, 'name': 'theme'}], 'details_saved_at': timezone.now(),
        },
    )
    Candidate.objects.create(user=user, title=title)


def ids(html, kind='movie'):
    """TMDB's numbers of the tiles on the screen (not the spares) of one kind, in order."""
    html = re.sub(r'<template>.*?</template>', '', html, flags=re.DOTALL)
    return [int(number) for number in re.findall(rf'class="tile" href="/{kind}/(\d+)/"', html)]


def spares(html, kind='movie'):
    hidden = ''.join(re.findall(r'<template>(.*?)</template>', html, flags=re.DOTALL))
    return [int(number) for number in re.findall(rf'class="tile" href="/{kind}/(\d+)/"', hidden)]


def suggestions(client):
    return client.get('/search/suggestions/').content.decode()


def press(client, kind='movie', on_screen=()):
    """↻ as htmx sends it: the kind and TMDB's numbers of the tiles on the screen."""
    return client.post(SHOW_OTHERS, {'kind': kind, 'tmdb_id': list(on_screen)}, headers=HTMX).content.decode()


def press_on(client, kind='movie'):
    """↻ on what the page shows now."""
    return press(client, kind, ids(suggestions(client), kind))


def undo(client, kind='movie'):
    return client.post(UNDO, {'kind': kind}, headers=HTMX).content.decode()


def rows(user):
    return sorted(SentAway.objects.filter(user=user).values_list('kind', 'tmdb_id', 'sent_away_at', 'before'))


def test_show_others_shows_ten_other_titles(client_of, user, respx_mock):
    trending(respx_mock, movies=range(1, 21))
    assert ids(suggestions(client_of)) == list(range(1, 11))

    answer = press_on(client_of)

    assert ids(answer) == list(range(11, 21))
    # The ones sent away wait at the end, as spares.
    assert spares(answer) == list(range(1, 11))
    # Reloading the page keeps it: the line is saved, not only drawn.
    assert ids(suggestions(client_of)) == list(range(11, 21))


def test_the_ones_sent_away_come_back_only_after_the_rest(client_of, user, respx_mock, clock):
    trending(respx_mock, movies=range(1, 16))

    assert ids(press_on(client_of)) == [11, 12, 13, 14, 15, 1, 2, 3, 4, 5]
    clock.shift(60)
    # The first ones sent away come back first: 6 to 10 have waited longest.
    assert ids(press_on(client_of)) == [6, 7, 8, 9, 10, 1, 2, 3, 4, 5]


def test_the_line_starts_again_from_the_top_when_used_up(client_of, user, respx_mock, clock):
    trending(respx_mock, movies=range(1, 21))

    assert ids(press_on(client_of)) == list(range(11, 21))
    clock.shift(60)
    assert ids(press_on(client_of)) == list(range(1, 11))
    clock.shift(60)
    assert ids(press_on(client_of)) == list(range(11, 21))


def test_each_press_keeps_five_of_mine_and_five_popular(client_of, user, respx_mock):
    for_you(user, mine=range(50, 63), popular=range(70, 82), respx_mock=respx_mock)
    assert ids(suggestions(client_of)) == [*range(50, 55), *range(70, 75)]

    answer = press_on(client_of)

    # My decision on the card: my own and the popular ones each move along their own line.
    assert ids(answer) == [*range(55, 60), *range(75, 80)]
    assert spares(answer) == [60, 61, 62, *range(50, 55), 80, 81, *range(70, 75)]


def test_a_new_line_from_the_daily_task_keeps_the_ones_sent_away_at_the_back(client_of, user, respx_mock):
    # No popular titles: all ten are mine.
    for_you(user, mine=range(50, 63), popular=[], respx_mock=respx_mock)
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    assert ids(press_on(client_of)) == [60, 61, 62, *range(50, 57)]

    # The daily task finds new candidates: 40 was never sent away, so it comes first, and 50 to 59 stay at the back.
    Candidate.objects.filter(user=user).delete()
    for number in (40, *range(50, 63)):
        candidate(user, number)

    assert ids(suggestions(client_of)) == [40, 60, 61, 62, *range(50, 56)]


def test_only_the_titles_on_screen_are_sent_away(client_of, user, respx_mock):
    trending(respx_mock, movies=range(1, 21))

    # A spare (11) took the place of an added title (1), and htmx sends what is on the screen. 999 is not in my line.
    answer = press(client_of, on_screen=[11, *range(2, 11), 999])

    assert sorted(SentAway.objects.values_list('tmdb_id', flat=True)) == list(range(2, 12))
    assert ids(answer) == [1, *range(12, 21)]


def test_the_form_without_htmx_sends_away_what_is_shown_and_goes_back_to_search(client_of, user, respx_mock):
    trending(respx_mock, movies=range(1, 21))

    answer = client_of.post(SHOW_OTHERS, {'kind': 'movie'})

    assert answer.status_code == 302
    assert answer.url == '/search/'
    assert sorted(SentAway.objects.values_list('tmdb_id', flat=True)) == list(range(1, 11))


def test_movies_and_series_do_not_affect_each_other(client_of, user, respx_mock):
    trending(respx_mock, movies=range(1, 21), series=range(101, 121))
    page = suggestions(client_of)
    assert ids(page, 'series') == list(range(101, 111))

    answer = press(client_of, 'movie', ids(page))

    # The answer is the movie block only, so the series on the page stay as they are.
    assert 'id="suggestions-movie"' in answer
    assert 'id="suggestions-series"' not in answer
    assert ids(answer, 'series') == []
    page = suggestions(client_of)
    assert ids(page, 'movie') == list(range(11, 21))
    assert ids(page, 'series') == list(range(101, 111))

    # And the other way round.
    press(client_of, 'series', ids(page, 'series'))
    assert ids(suggestions(client_of), 'movie') == list(range(11, 21))
    assert ids(suggestions(client_of), 'series') == list(range(111, 121))


def test_undo_brings_back_the_ten_that_were_on_screen(client_of, user, respx_mock):
    trending(respx_mock, movies=range(1, 21))
    before = suggestions(client_of)

    answer = press_on(client_of)
    assert 'Undo' in answer
    # Undo shows for 2 seconds (my decision on the card).
    assert 'animation-delay: 2s' in answer

    answer = undo(client_of)

    assert ids(answer) == ids(before) == list(range(1, 11))
    assert spares(answer) == spares(before)
    assert rows(user) == []
    # Nothing to undo once it is undone: no Undo button in the answer.
    assert '>Undo<' not in answer


def test_undo_puts_back_when_a_title_was_sent_away_before(client_of, user, respx_mock, clock):
    trending(respx_mock, movies=range(1, 21))
    press_on(client_of)
    clock.shift(60)
    press_on(client_of)
    clock.shift(60)
    after_two = rows(user)
    shown_after_two = ids(suggestions(client_of))

    press_on(client_of)  # sends 1 to 10 away a second time
    clock.shift(1)
    answer = undo(client_of)

    assert rows(user) == after_two
    assert ids(answer) == shown_after_two == list(range(1, 11))


def test_undo_is_too_late_after_a_few_seconds(client_of, user, respx_mock, clock):
    trending(respx_mock, movies=range(1, 21))
    press_on(client_of)
    sent = rows(user)
    clock.shift(6)

    answer = undo(client_of)

    assert 'It is too late to undo that.' in answer
    assert rows(user) == sent
    assert ids(answer) == list(range(11, 21))


def test_undo_is_not_offered_when_the_page_opens(client_of, user, respx_mock):
    trending(respx_mock, movies=range(1, 21))
    assert '>Undo<' not in suggestions(client_of)


def test_another_accounts_line_never_changes(client_of, user, other, respx_mock):
    trending(respx_mock, movies=range(1, 21))
    theirs = Client()
    theirs.force_login(other)

    press_on(theirs)
    assert rows(user) == []
    assert ids(suggestions(client_of)) == list(range(1, 11))

    # And my Undo never touches theirs.
    press_on(client_of)
    theirs_before = rows(other)
    undo(client_of)
    assert rows(other) == theirs_before
    assert ids(suggestions(theirs)) == list(range(11, 21))


def test_a_tmdb_problem_sends_nothing_away(client_of, user, respx_mock):
    respx_mock.get(TRENDING_MOVIE).respond(500)

    answer = press(client_of, on_screen=range(1, 11))

    assert 'role="alert"' in answer
    assert rows(user) == []


def test_a_wrong_kind_is_refused(client_of):
    assert client_of.post(SHOW_OTHERS, {'kind': 'book'}, headers=HTMX).status_code == 400
    assert client_of.post(UNDO, {}, headers=HTMX).status_code == 400


def test_login_is_needed(client, db):
    assert client.post(SHOW_OTHERS, {'kind': 'movie'}).status_code == 302
    assert not SentAway.objects.exists()


# In a real browser.


def test_in_a_browser_only_its_own_block_changes_and_undo_goes_after_a_moment(live_server, page, user, respx_mock):
    trending(respx_mock, movies=range(1, 21), series=range(101, 121))
    page.route('https://image.tmdb.org/**', lambda route: route.abort())
    page.goto(live_server.url)
    page.get_by_label('Username').fill('made-up-user')
    page.get_by_label('Password').fill('made-up-password')
    page.get_by_role('button', name='Log in').click()
    page.goto(live_server.url + '/search/')
    movies = page.locator('#suggestions-movie .tile strong')
    series = page.locator('#suggestions-series .tile strong')
    expect(movies).to_have_count(10)
    series_before = series.all_inner_texts()

    with page.expect_request('**/show-others/') as request:
        page.locator('#suggestions-movie').get_by_role('button', name='Show others').click()

    # htmx sends the movies on the screen (1 to 10), not the spares and not the series.
    sent = sorted(int(number) for number in re.findall(r'tmdb_id=(\d+)', request.value.post_data))
    assert sent == list(range(1, 11))
    expect(movies.first).to_have_text('Made-up Movie 11')
    assert movies.all_inner_texts() == [f'Made-up Movie {number}' for number in range(11, 21)]
    assert series.all_inner_texts() == series_before
    # Undo is there right after the press, and brings back the ten that were on the screen.
    page.get_by_role('button', name='Undo').click()
    expect(movies.first).to_have_text('Made-up Movie 1')
    assert movies.all_inner_texts() == [f'Made-up Movie {number}' for number in range(1, 11)]

    # Pressed again, the Undo goes by itself after 2 seconds.
    page.locator('#suggestions-movie').get_by_role('button', name='Show others').click()
    expect(page.get_by_role('button', name='Undo')).to_be_visible()
    expect(page.get_by_role('button', name='Undo')).to_be_hidden(timeout=4000)
    assert movies.all_inner_texts()[0] == 'Made-up Movie 11'
