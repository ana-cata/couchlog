"""The mood quiz, "What to watch now" (card #140): the points, the next card, the new titles, the results, and the page.

TMDB's answers are made up. An address a test does not set up fails the test if the app asks it, so a test that sets
up fewer addresses also proves that TMDB was not asked for the rest. "Today" is fixed."""

import datetime
import os

import httpx
import pytest
import time_machine
from django.contrib.auth.models import User
from django.utils import timezone
from playwright.sync_api import expect

from core import mood
from core.models import (
    Candidate,
    DroppedSeries,
    Episode,
    Profile,
    Rating,
    RemovedSeries,
    SentAway,
    Tag,
    Title,
    ToWatchItem,
    Watch,
)

# The browser's driver runs inside an event loop, and Django refuses database calls from there unless told it is fine.
os.environ.setdefault('DJANGO_ALLOW_ASYNC_UNSAFE', 'true')

TMDB = 'https://api.themoviedb.org/3'
DISCOVER_MOVIE = f'{TMDB}/discover/movie'
DISCOVER_TV = f'{TMDB}/discover/tv'
TRENDING_MOVIE = f'{TMDB}/trending/movie/week'
TRENDING_TV = f'{TMDB}/trending/tv/week'

NOW = datetime.datetime(2026, 12, 3, 12, 0, tzinfo=datetime.UTC)
TODAY = datetime.date(2026, 12, 3)
DRAMA, COMEDY = 18, 35
THEME = 200  # a made-up TMDB keyword

START, ANSWER, ADD = '/mood/', '/mood/answer/', '/mood/add/'
HTMX = {'HX-Request': 'true'}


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


@pytest.fixture(autouse=True)
def no_dates_collected(monkeypatch):
    # + collects the title's Calendar dates from TMDB, like the To Watch button. Nothing here is about that.
    monkeypatch.setattr('core.views._collect_dates', lambda title: None)


def account(name):
    user = User.objects.create_user(username=name, password='made-up-password')
    Profile.objects.create(user=user, timezone='Europe/Lisbon')
    return user


@pytest.fixture
def user(db):
    return account('made-up-user')


@pytest.fixture
def client_of(client, user):
    client.force_login(user)
    return client


def named(*numbers):
    return [{'id': number, 'name': f'Made-up {number}'} for number in numbers]


def saved(kind, tmdb_id, genres=(), keywords=(), cast=(), runtime=None, overview=''):
    """A title in our own database with the given traits and its details already asked. No year, so the decade
    never counts."""
    return Title.objects.create(
        kind=kind,
        tmdb_id=tmdb_id,
        title=f'Saved {kind} {tmdb_id}',
        genres=named(*genres),
        keywords=named(*keywords),
        cast=named(*cast),
        runtime=runtime,
        overview=overview,
        details_saved_at=timezone.now(),
    )


def listed(user, title):
    ToWatchItem.objects.create(user=user, title=title)
    return title


def found(kind, tmdb_id, genre_ids=()):
    """One title as TMDB's discover or trending lists give it."""
    name, date = ('title', 'release_date') if kind == 'movie' else ('name', 'first_air_date')
    return {'id': tmdb_id, name: f'New {kind} {tmdb_id}', date: '2015-05-01', 'poster_path': None, 'genre_ids': list(genre_ids), 'overview': f'What new {tmdb_id} is about.'}


def details(kind, tmdb_id, genres=(), keywords=(), runtime=None):
    """TMDB's own page of a title, with its keywords and credits."""
    name, date = ('title', 'release_date') if kind == 'movie' else ('name', 'first_air_date')
    answer = {
        'id': tmdb_id, name: f'New {kind} {tmdb_id}', date: '2015-05-01', 'poster_path': None,
        'overview': f'What new {tmdb_id} is about.', 'genres': named(*genres), 'credits': {'cast': [], 'crew': []},
    }
    if kind == 'movie':
        answer['runtime'] = runtime
        answer['keywords'] = {'keywords': named(*keywords)}
    else:
        answer['episode_run_time'] = [runtime] if runtime else []
        answer['keywords'] = {'results': named(*keywords)}
    return answer


def details_route(respx_mock, kind, by_id):
    """TMDB's own page of each title, from `by_id` (TMDB number -> answer)."""
    path = 'movie' if kind == 'movie' else 'tv'

    def answer(request):
        return httpx.Response(200, json=by_id[int(request.url.path.rsplit('/', 1)[1])])

    return respx_mock.get(host='api.themoviedb.org', path__regex=rf'^/3/{path}/\d+$').mock(side_effect=answer)


def answered(kind, *pairs):
    """Answers as the quiz reads them: [(title, answer)]."""
    return mood.answered_titles(kind, [(title.tmdb_id, answer) for title, answer in pairs])


# The points.


@pytest.mark.django_db
def test_each_answer_gives_its_points_to_every_trait_of_its_card():
    one = saved('movie', 1, genres=[DRAMA], keywords=[THEME])
    two = saved('movie', 2, genres=[DRAMA])
    three = saved('movie', 3, genres=[COMEDY])
    four = saved('movie', 4, genres=[COMEDY, DRAMA])

    points = mood.mood(answered('movie', (one, 'add'), (two, 'yes'), (three, 'unsure'), (four, 'no')))

    # + 2, right 1, up (unsure) 0.5, left −1.
    assert points[('keyword', THEME)] == 2
    assert points[('genre', DRAMA)] == 2 + 1 - 1
    assert points[('genre', COMEDY)] == 0.5 - 1


@pytest.mark.django_db
def test_length_is_short_under_100_minutes_for_a_movie_and_30_for_a_series():
    assert ('length', 'short') in mood.traits(saved('movie', 1, runtime=99))
    assert ('length', 'long') in mood.traits(saved('movie', 2, runtime=100))
    assert ('length', 'short') in mood.traits(saved('series', 3, runtime=29))
    assert ('length', 'long') in mood.traits(saved('series', 4, runtime=30))
    # No length known: no length trait.
    assert not any(name == 'length' for name, _ in mood.traits(saved('movie', 5)))


def test_the_answers_are_read_from_the_page_and_anything_else_is_skipped():
    text = '603:yes,27205:no,abc:yes,12:maybe,603:no,,99:add,7:unsure,8:done'

    assert mood.parse(text) == [(603, 'yes'), (27205, 'no'), (99, 'add'), (7, 'unsure')]
    assert mood.as_text(mood.parse(text)) == '603:yes,27205:no,99:add,7:unsure'
    assert mood.parse('') == []


def test_new_titles_come_every_3rd_card_up_to_the_6th_then_every_2nd():
    assert [number for number in range(1, 15) if mood.is_new_turn(number)] == [3, 6, 8, 10, 12, 14]


# The next card.


def test_the_next_card_follows_the_points(user):
    first = listed(user, saved('movie', 1, genres=[DRAMA]))
    comedy = listed(user, saved('movie', 2, genres=[COMEDY]))
    drama = listed(user, saved('movie', 3, genres=[DRAMA]))

    # Nothing answered yet: every score is 0, so the lower TMDB number comes first.
    assert mood.next_card(user, 'movie', []) == (first, False, '')
    # Yes to a drama: the other drama comes before the comedy.
    assert mood.next_card(user, 'movie', answered('movie', (first, 'yes'))) == (drama, False, '')
    # Not now to a drama: the comedy comes first.
    assert mood.next_card(user, 'movie', answered('movie', (first, 'no'))) == (comedy, False, '')


def test_every_5th_card_is_the_one_the_quiz_knows_least_about(user):
    shown = [listed(user, saved('movie', number, genres=[DRAMA])) for number in (1, 2, 3, 4)]
    best = listed(user, saved('movie', 5, genres=[DRAMA]))
    unknown = listed(user, saved('movie', 6, genres=[COMEDY]))
    answers = answered('movie', *[(title, 'yes') for title in shown])

    # Card 5 is the comedy, the only genre never answered, even though the drama has the most points.
    assert mood.score(mood.mood(answers), best) > mood.score(mood.mood(answers), unknown)
    assert mood.next_card(user, 'movie', answers) == (unknown, False, '')
    # Card 6 is a new turn; card 7 follows the points again (TMDB has nothing new here).


def test_a_new_card_comes_from_tmdb_by_the_trait_with_the_most_points(user, respx_mock):
    one = listed(user, saved('movie', 1, genres=[DRAMA], keywords=[THEME]))
    two = listed(user, saved('movie', 2, genres=[COMEDY], keywords=[THEME]))
    listed(user, saved('movie', 3))
    discover = respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [found('movie', 900)]})
    details_route(respx_mock, 'movie', {900: details('movie', 900, genres=[DRAMA], keywords=[THEME], runtime=95)})

    card, is_new, problem = mood.next_card(user, 'movie', answered('movie', (one, 'yes'), (two, 'yes')))

    # Card 3 is the first new one, from the popular list. The theme has 2 points, more than either genre.
    assert (card.tmdb_id, is_new, problem) == (900, True, '')
    asked = discover.calls[0].request.url.params
    assert asked['with_keywords'] == str(THEME)
    assert asked['sort_by'] == 'popularity.desc'
    # Only titles with enough votes, so not an unreleased one.
    assert asked['vote_count.gte'] == '200'
    # It is saved in our own database with its details (design rule 6), and nobody's list changed.
    assert card.overview == 'What new 900 is about.'
    assert card.runtime == 95
    assert ToWatchItem.objects.count() == 3


def test_new_titles_take_turns_popular_best_rated_and_trending(user, respx_mock):
    liked = saved('movie', 1, genres=[DRAMA])

    def discover(request):
        # The popular list has 910 and 911, the best-rated one 920 and 921.
        first = 910 if request.url.params['sort_by'] == 'popularity.desc' else 920
        return httpx.Response(200, json={'results': [found('movie', first), found('movie', first + 1)]})

    respx_mock.get(DISCOVER_MOVIE).mock(side_effect=discover)
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': [found('movie', 930)]})
    points = mood.mood([(liked, 'yes')])

    def in_order(turn):
        return [result['tmdb_id'] for result in mood._found_new(user, 'movie', points, [1], turn)]

    # One from each list in turn; a list that runs out (trending) is skipped. `turn` says which list starts.
    assert in_order(0) == [910, 920, 930, 911, 921]
    assert in_order(1) == [920, 930, 910, 921, 911]
    assert in_order(2) == [930, 910, 920, 911, 921]


def test_the_new_cards_take_turns_too(user, respx_mock):
    one = listed(user, saved('movie', 1, genres=[DRAMA]))
    listed(user, saved('movie', 2, genres=[DRAMA]))
    earlier_new = saved('movie', 910, genres=[DRAMA])
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [found('movie', 920)]})
    details_route(respx_mock, 'movie', {920: details('movie', 920, genres=[DRAMA])})

    # Card 3 is new, and one new title (910, not on my list) was shown already: this one is from the best-rated list.
    card, is_new, _ = mood.next_card(user, 'movie', answered('movie', (one, 'yes'), (earlier_new, 'yes')))

    assert (card.tmdb_id, is_new) == (920, True)
    assert respx_mock.calls[0].request.url.params['sort_by'] == 'vote_average.desc'


def test_a_title_watched_listed_dropped_rated_or_shown_is_never_a_new_card(user, respx_mock):
    watched = saved('series', 801)
    Watch.objects.create(
        user=user, title=watched,
        episode=Episode.objects.create(title=watched, tmdb_id=1, season_number=1, episode_number=1), watched_on=TODAY,
    )
    on_list = listed(user, saved('series', 802))
    DroppedSeries.objects.create(user=user, title=saved('series', 803))
    Rating.objects.create(user=user, title=saved('series', 804), stars=4)
    shown = saved('series', 805)
    already = answered('series', (on_list, 'yes'), (shown, 'yes'))
    respx_mock.get(TRENDING_TV).respond(json={'results': [found('series', number) for number in (801, 802, 803, 804, 805, 806)]})
    respx_mock.get(DISCOVER_TV).respond(json={'results': []})
    details_route(respx_mock, 'series', {806: details('series', 806, runtime=25)})

    card, is_new, _ = mood.next_card(user, 'series', already)

    assert (card.tmdb_id, is_new) == (806, True)
    # A series' length is its typical episode: 25 minutes is short.
    assert ('length', 'short') in mood.traits(card)


def test_my_cards_are_never_watched_dropped_shown_or_of_the_other_kind(user):
    watched = listed(user, saved('series', 1))
    episode = Episode.objects.create(title=watched, tmdb_id=1, season_number=1, episode_number=1)
    Watch.objects.create(user=user, title=watched, episode=episode, watched_on=TODAY)
    DroppedSeries.objects.create(user=user, title=listed(user, saved('series', 2)))
    shown = listed(user, saved('series', 3))
    removed = saved('series', 4)
    ToWatchItem.objects.create(user=user, title=removed, removed_at=NOW)
    listed(user, saved('movie', 5))
    good = listed(user, saved('series', 6))

    assert mood.my_cards(user, 'series', [shown.tmdb_id]) == [good]


def test_movies_and_series_never_mix(user):
    film = listed(user, saved('movie', 10, genres=[DRAMA]))
    series = listed(user, saved('series', 10, genres=[DRAMA]))
    other_series = listed(user, saved('series', 11, genres=[DRAMA]))

    # An answer about the movie 10 means the series 10 when the quiz is about series: only series are read.
    answers = mood.answered_titles('series', [(10, 'yes')])
    assert answers == [(series, 'yes')]
    assert mood.next_card(user, 'series', answers) == (other_series, False, '')
    assert mood.next_card(user, 'movie', []) == (film, False, '')


def test_another_accounts_list_is_never_used(user, respx_mock):
    other = account('other-user')
    listed(other, saved('movie', 1, genres=[DRAMA]))
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [found('movie', 900)]})
    details_route(respx_mock, 'movie', {900: details('movie', 900)})

    # My list is empty: the first card is a new title, never the other account's.
    card, is_new, _ = mood.next_card(user, 'movie', [])

    assert (card.tmdb_id, is_new) == (900, True)
    assert mood.my_cards(user, 'movie', []) == []


def test_an_empty_list_still_works_with_new_titles_only(user, respx_mock):
    # Nothing has points yet: the most popular of all, then the trending ones.
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [found('movie', 900)]})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': [found('movie', 901)]})
    details_route(respx_mock, 'movie', {900: details('movie', 900), 901: details('movie', 901)})

    first, is_new, _ = mood.next_card(user, 'movie', [])
    second, _, _ = mood.next_card(user, 'movie', answered('movie', (first, 'unsure')))
    third, _, _ = mood.next_card(user, 'movie', answered('movie', (first, 'unsure'), (second, 'no')))

    assert (first.tmdb_id, is_new, second.tmdb_id) == (900, True, 901)
    # TMDB has nothing more: no card, so the page shows the results.
    assert third is None


def test_when_tmdb_fails_the_card_comes_from_my_list_with_a_friendly_line(user, respx_mock):
    one = listed(user, saved('movie', 1, genres=[DRAMA]))
    two = listed(user, saved('movie', 2, genres=[DRAMA]))
    three = listed(user, saved('movie', 3, genres=[DRAMA]))
    respx_mock.get(DISCOVER_MOVIE).respond(500)

    card, is_new, problem = mood.next_card(user, 'movie', answered('movie', (one, 'yes'), (two, 'yes')))

    assert (card, is_new) == (three, False)
    assert 'TMDB answered with an error' in problem


# The results.


def test_the_results_are_new_titles_that_fit_the_mood_never_titles_from_my_list(user, respx_mock):
    mine = listed(user, saved('movie', 1, genres=[DRAMA]))
    liked = saved('movie', 900, genres=[DRAMA])
    added = listed(user, saved('movie', 901, genres=[DRAMA], keywords=[THEME]))
    unsure = saved('movie', 902, genres=[COMEDY])
    not_now = saved('movie', 903, genres=[DRAMA])
    answers = answered('movie', (mine, 'yes'), (liked, 'yes'), (added, 'add'), (unsure, 'unsure'), (not_now, 'no'))
    discover = respx_mock.get(DISCOVER_MOVIE).respond(
        json={'results': [found('movie', number) for number in (1, 900, 950, 951, 952)]}
    )

    ideas, problem = mood.new_ideas(user, 'movie', answers)

    # The one added with + is first (its theme has the points of +), with its ✓; then the yes, then the unsure. "Not now"
    # and my own list never come. Two more come from TMDB by the best trait (drama), not shown before.
    assert [(idea['tmdb_id'], idea['on_list']) for idea in ideas] == [
        (901, True), (900, False), (902, False), (950, False), (951, False),
    ]
    assert problem == ''
    assert discover.calls[0].request.url.params['with_genres'] == str(DRAMA)


def test_when_tmdb_fails_the_results_keep_what_the_quiz_showed(user, respx_mock):
    liked = saved('movie', 900, genres=[DRAMA])
    respx_mock.get(DISCOVER_MOVIE).respond(500)

    ideas, problem = mood.new_ideas(user, 'movie', answered('movie', (liked, 'yes')))

    assert [idea['tmdb_id'] for idea in ideas] == [900]
    assert 'TMDB answered with an error' in problem


# The page.


def test_home_has_the_way_in(client_of):
    page = client_of.get('/').content.decode()

    assert f'href="{START}"' in page
    assert 'What should I watch?' in page


def test_the_start_asks_movie_or_series(client_of):
    page = client_of.get(START).content.decode()

    assert 'What to watch now' in page
    assert 'value="movie"' in page
    assert 'value="series"' in page


def test_a_card_from_my_list_has_the_check_and_a_new_one_has_the_plus(client_of, user, respx_mock):
    one = listed(user, saved('movie', 1, genres=[DRAMA], runtime=112, overview='What one is about.'))
    two = listed(user, saved('movie', 2, genres=[DRAMA]))
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': [found('movie', 900)]})
    details_route(respx_mock, 'movie', {900: details('movie', 900, genres=[DRAMA])})

    first = client_of.post(ANSWER, {'kind': 'movie'}).content.decode()
    third = client_of.post(ANSWER, {'kind': 'movie', 'answers': f'{one.tmdb_id}:yes', 'card': two.tmdb_id, 'answer': 'yes'}).content.decode()

    assert 'Saved movie 1' in first
    assert 'What one is about.' in first
    assert '1h 52min' in first
    assert 'On your To Watch list' in first
    assert f'action="{ADD}"' not in first and f'formaction="{ADD}"' not in first
    assert 'New movie 900' in third
    assert f'formaction="{ADD}"' in third
    # The answers so far go back with the next answer.
    assert 'name="answers" value="1:yes,2:yes"' in third


def test_the_swipes_save_nothing(client_of, user, respx_mock):
    one = listed(user, saved('movie', 1, genres=[DRAMA]))
    two = listed(user, saved('movie', 2, genres=[DRAMA]))
    three = listed(user, saved('movie', 3, genres=[COMEDY]))
    Rating.objects.create(user=user, title=one, stars=5)
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    before = everything_of(user)

    client_of.post(ANSWER, {'kind': 'movie'})
    client_of.post(ANSWER, {'kind': 'movie', 'answers': '', 'card': one.tmdb_id, 'answer': 'yes'})
    client_of.post(ANSWER, {'kind': 'movie', 'answers': '1:yes', 'card': two.tmdb_id, 'answer': 'unsure'})
    client_of.post(ANSWER, {'kind': 'movie', 'answers': '1:yes,2:unsure', 'card': three.tmdb_id, 'answer': 'no'})
    results = client_of.post(ANSWER, {'kind': 'movie', 'answers': '1:yes,2:unsure,3:no', 'answer': 'done'})

    assert 'New ideas' in results.content.decode()
    # Not one row of mine changed: no list, rating, watch, For you candidate or anything else.
    assert everything_of(user) == before


def everything_of(user):
    tables = (Profile, Watch, ToWatchItem, DroppedSeries, RemovedSeries, Rating, Tag, SentAway, Candidate)
    return {table.__name__: list(table.objects.filter(user=user).order_by('id').values()) for table in tables}


def test_plus_adds_to_to_watch_and_its_check_on_the_results_takes_it_off(client_of, user, respx_mock):
    new = saved('movie', 900, genres=[DRAMA])
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    assert not ToWatchItem.objects.exists()

    page = client_of.post(ADD, {'kind': 'movie', 'answers': '', 'card': new.tmdb_id}).content.decode()

    # Nothing else to show: the results, with the new title and its ✓.
    assert ToWatchItem.objects.get(user=user, title=new).removed_at is None
    assert 'Added “Saved movie 900” to your To Watch list.' in page
    assert 'New ideas' in page
    assert 'Remove from To Watch' in page

    # The ✓ is the To Watch button of Search: pressing it takes the title off again.
    client_of.post('/to-watch/remove/', {'kind': 'movie', 'tmdb_id': new.tmdb_id, 'corner': '1'}, headers=HTMX)

    assert not ToWatchItem.objects.filter(user=user, removed_at=None).exists()


def test_a_made_up_card_counts_for_nothing(client_of, user, respx_mock):
    listed(user, saved('movie', 1))
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})

    page = client_of.post(ANSWER, {'kind': 'movie', 'answers': '777:yes', 'card': 999, 'answer': 'yes'}).content.decode()
    client_of.post(ADD, {'kind': 'movie', 'answers': '', 'card': 999})

    # Titles nobody saved are not answers: the first card of my list is still next, and nothing was added.
    assert 'name="answers" value=""' in page
    assert 'Saved movie 1' in page
    assert ToWatchItem.objects.count() == 1


def test_the_card_shows_the_year_the_length_and_up_to_2_genres():
    from core.views import _card_line

    film = Title(kind='movie', tmdb_id=1, title='Made-up', year='2010', runtime=148, genres=named(DRAMA, COMEDY, THEME))
    series = Title(kind='series', tmdb_id=2, title='Made-up', year='2019', runtime=30, genres=named(COMEDY))
    unknown = Title(kind='movie', tmdb_id=3, title='Made-up')

    assert _card_line(film) == f'2010 · 2h 28min · Made-up {DRAMA}, Made-up {COMEDY}'
    assert _card_line(series) == f'2019 · 30 min episodes · Made-up {COMEDY}'
    assert _card_line(unknown) == 'Year unknown'


def test_a_wrong_kind_is_refused(client_of):
    assert client_of.post(ANSWER, {'kind': 'book'}).status_code == 400
    assert client_of.post(ADD, {'kind': 'book', 'card': 1}).status_code == 400


def test_with_htmx_the_series_added_with_plus_asks_for_its_episodes_right_after(client_of, user, respx_mock):
    new = saved('series', 900)
    respx_mock.get(DISCOVER_TV).respond(json={'results': []})
    respx_mock.get(TRENDING_TV).respond(json={'results': []})

    page = client_of.post(ADD, {'kind': 'series', 'answers': '', 'card': new.tmdb_id}, headers=HTMX).content.decode()

    assert 'hx-post="/to-watch/collect/"' in page


# In a real browser.


def log_in(page, live_server):
    page.route('https://image.tmdb.org/**', lambda route: route.abort())
    page.goto(live_server.url)
    page.get_by_label('Username').fill('made-up-user')
    page.get_by_label('Password').fill('made-up-password')
    page.get_by_role('button', name='Log in').click()


def card_shows(page, name):
    """Wait for the card with this name, then for htmx to set up its buttons (htmx keeps its own data on each element
    it has set up, with `initHash` once it is done). A swipe or key pressed in the moment between the two goes nowhere,
    which only a test is fast enough to do, mostly on a busy machine."""
    expect(page.locator('.mood-card h2')).to_have_text(name)
    page.wait_for_function(
        """() => {
            const button = document.querySelector('.mood-answers [data-swipe="right"]');
            const data = button && button['htmx-internal-data'];
            return Boolean(data && data.initHash);
        }"""
    )


def test_in_a_browser_swipe_press_add_and_see_the_new_ideas(live_server, page, user, respx_mock):
    listed(user, saved('movie', 11, genres=[DRAMA]))
    listed(user, saved('movie', 12, genres=[DRAMA]))
    listed(user, saved('movie', 13, genres=[COMEDY]))
    listed(user, saved('movie', 14, genres=[COMEDY]))
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': [found('movie', 900)]})
    details_route(respx_mock, 'movie', {900: details('movie', 900, genres=[DRAMA])})
    page.set_viewport_size({'width': 390, 'height': 844})
    log_in(page, live_server)

    page.get_by_role('button', name='What should I watch?').click()
    page.get_by_role('button', name='Movie').click()
    card_shows(page, 'Saved movie 11')
    # The card and its four buttons fit on a phone's screen without scrolling.
    assert page.evaluate('document.querySelector(".mood-answers").getBoundingClientRect().bottom') <= 844

    # The right arrow key says yes.
    page.keyboard.press('ArrowRight')
    card_shows(page, 'Saved movie 12')
    # A swipe to the left (a drag with the mouse) says not now.
    box = page.locator('.mood-card').bounding_box()
    middle_x, middle_y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    page.mouse.move(middle_x, middle_y)
    page.mouse.down()
    page.mouse.move(middle_x - 150, middle_y, steps=5)
    page.mouse.up()
    # Card 3 is a new title, with + on its poster.
    card_shows(page, 'New movie 900')
    plus = page.get_by_role('button', name='Add to To Watch')
    # It is the small round button of Search's tiles, not stretched across the poster.
    box = plus.bounding_box()
    assert abs(box['width'] - box['height']) < 1
    plus.click()
    expect(page.get_by_text('Added “New movie 900” to your To Watch list.')).to_be_visible()
    card_shows(page, 'Saved movie 13')
    page.get_by_role('button', name='Unsure').click()
    card_shows(page, 'Saved movie 14')

    # The down arrow ends the quiz: the new title added with + is in the new ideas, with its ✓, and my list is not.
    page.keyboard.press('ArrowDown')
    expect(page.get_by_role('heading', name='New ideas')).to_be_visible()
    expect(page.locator('.results .tile strong')).to_have_text(['New movie 900'])
    expect(page.locator('.results').get_by_role('button', name='Remove from To Watch')).to_be_visible()
    assert ToWatchItem.objects.filter(user=user, title__tmdb_id=900, removed_at=None).exists()


def test_in_a_browser_the_quiz_sits_in_the_middle_and_the_swipe_flows(live_server, page, user, respx_mock):
    for number in (11, 12, 13):
        listed(user, saved('movie', number, genres=[DRAMA]))
    respx_mock.get(DISCOVER_MOVIE).respond(json={'results': []})
    respx_mock.get(TRENDING_MOVIE).respond(json={'results': []})
    page.set_viewport_size({'width': 390, 'height': 844})
    log_in(page, live_server)
    page.get_by_role('button', name='What should I watch?').click()
    # Something tall above the quiz (like the demo's line, here taller) pushes the card's buttons off the screen.
    page.evaluate(
        """() => {
            const above = document.createElement('p');
            above.style.height = '300px';
            document.querySelector('main').prepend(above);
        }"""
    )
    page.get_by_role('button', name='Movie').click()
    card_shows(page, 'Saved movie 11')

    # The page scrolls so the whole quiz shows below the bar at the top: the card's top and the buttons' bottom.
    page.wait_for_function(
        """() => {
            const bar = document.querySelector('.site-header').getBoundingClientRect().bottom;
            const card = document.querySelector('.mood-card').getBoundingClientRect();
            const buttons = document.querySelector('.mood-answers').getBoundingClientRect();
            return card.top >= bar && buttons.bottom <= window.innerHeight;
        }"""
    )

    box = page.locator('.mood-card').bounding_box()
    middle_x, middle_y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
    # While the card is dragged far enough to the right, Yes lights up; brought back and let go, nothing is answered.
    page.mouse.move(middle_x, middle_y)
    page.mouse.down()
    page.mouse.move(middle_x + 120, middle_y, steps=5)
    expect(page.get_by_role('button', name='Yes')).to_have_class('leaning')
    page.mouse.move(middle_x + 10, middle_y, steps=20)
    expect(page.get_by_role('button', name='Yes')).not_to_have_class('leaning')
    page.mouse.up()
    expect(page.locator('.mood-card h2')).to_have_text('Saved movie 11')

    # A quick flick, shorter than a full swipe, still answers: up, so unsure.
    page.mouse.move(middle_x, middle_y)
    page.mouse.down()
    page.mouse.move(middle_x, middle_y - 40, steps=2)
    page.mouse.up()
    card_shows(page, 'Saved movie 12')
