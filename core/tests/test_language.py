"""The EN | PT switch (card #147, docs/language.md): English for everyone first, Portuguese from Portugal when pressed.

Pressing the other language is the undo. The names of movies, series and episodes never change. TMDB is never asked for
real: its answers here are made up, and the clock is fixed.
"""

import datetime

import pytest
import time_machine
from django.conf import settings
from django.contrib.auth.models import User
from django.test import Client
from django.utils import translation

from core import releases, tmdb
from core.management.commands import translations
from core.models import Profile, Title, Watch

TODAY = datetime.datetime(2026, 12, 4, 12, 0, tzinfo=datetime.UTC)
PORTUGUESE = 'pt-pt'


@pytest.fixture(autouse=True)
def fixed_today():
    with time_machine.travel(TODAY, tick=False):
        yield


def make_user(name='made-up-user', language=''):
    user = User.objects.create_user(username=name, password='made-up-password')
    Profile.objects.create(user=user, timezone='Europe/Lisbon', language=language)
    return user


def signed_in(user):
    client = Client()
    client.force_login(user)
    return client


def press(client, language, next_url='/'):
    return client.post('/language/', {'language': language, 'next': next_url})


def make_movie(**fields):
    defaults = {
        'kind': 'movie',
        'tmdb_id': 500,
        'title': 'Made-up Movie',
        'year': '2020',
        'overview': 'An English summary.',
        'overview_pt': 'Um resumo em português.',
        'runtime': 100,
        'genres': [{'id': 35, 'name': 'Comedy'}],
    }
    return Title.objects.create(**{**defaults, **fields})


# --- the switch -----------------------------------------------------------------------------------------------


@pytest.mark.django_db
def test_english_is_what_everyone_sees_first():
    client = signed_in(make_user())

    page = client.get('/').content.decode()

    assert '<html lang="en"' in page
    assert '>Search</a>' in page and '>Up Next</h1>' in page
    assert 'Pesquisar' not in page
    # The switch is there, with English marked as the one in use.
    assert 'value="en" lang="en" title="English" aria-label="English" aria-current="true"' in page
    assert 'value="pt-pt" lang="pt-PT" title="Português" aria-label="Português">PT</button>' in page


@pytest.mark.django_db
def test_pressing_pt_turns_the_pages_into_portuguese_and_saves_it_on_the_account():
    user = make_user()
    client = signed_in(user)

    response = press(client, PORTUGUESE, '/calendar/')

    # Back to the page it was pressed on.
    assert response.status_code == 302 and response.url == '/calendar/'
    assert Profile.objects.get(user=user).language == PORTUGUESE
    page = client.get('/').content.decode()
    assert '<html lang="pt-PT"' in page
    for words in ['>Pesquisar</a>', '>Filmes</a>', '>Séries</a>', '>Calendário</a>', '>Perfil</a>', '>Sobre</a>',
                  '>Novidades</h1>', '>A seguir</h1>', 'O que devo ver?']:
        assert words in page
    assert 'value="pt-pt" lang="pt-PT" title="Português" aria-label="Português" aria-current="true"' in page


@pytest.mark.django_db
@pytest.mark.parametrize('address, words', [
    ('/search/', 'Pesquisar filmes e séries'),
    ('/movies/', 'Guarda aqui os filmes que queres ver.'),
    ('/movies/history/', 'Todos os filmes que marcas como vistos ficam aqui'),
    ('/series/watching/', 'Uma série aparece aqui quando marcas'),
    ('/series/finished/', 'As séries que viste até ao fim ficam aqui.'),
    ('/series/dropped/', 'Uma série que deixas de ver vem para aqui.'),
    ('/calendar/', 'Nada para breve.'),
    ('/profile/', 'Guardar fuso horário'),
    ('/about/', 'Sobre o Couchlog'),
    ('/welcome/', 'Boas-vindas ao Couchlog'),
    ('/mood/', 'Passa por alguns títulos'),
])
def test_every_main_page_is_in_portuguese(address, words):
    client = signed_in(make_user(language=PORTUGUESE))

    page = ' '.join(client.get(address).content.decode().split())

    assert words in page


@pytest.mark.django_db
def test_pressing_en_brings_english_back():
    user = make_user()
    client = signed_in(user)
    press(client, PORTUGUESE)

    press(client, 'en')

    assert Profile.objects.get(user=user).language == 'en'
    page = client.get('/').content.decode()
    assert '<html lang="en"' in page and '>Up Next</h1>' in page
    assert 'Novidades' not in page


@pytest.mark.django_db
def test_another_account_keeps_its_own_language():
    mine = signed_in(make_user('me'))
    theirs = signed_in(make_user('a-friend'))

    press(mine, PORTUGUESE)

    assert '>Up Next</h1>' in theirs.get('/').content.decode()
    assert Profile.objects.get(user__username='a-friend').language == ''


@pytest.mark.django_db
def test_the_choice_follows_the_account_to_another_browser():
    user = make_user()
    press(signed_in(user), PORTUGUESE)

    # Another browser has no note of the choice: the account's own language counts.
    elsewhere = signed_in(user)

    assert '>A seguir</h1>' in elsewhere.get('/').content.decode()


@pytest.mark.django_db
def test_the_login_page_has_the_switch_and_it_is_kept_in_the_browser(client):
    assert '>Log in</h1>' in client.get('/login/').content.decode()

    response = press(client, PORTUGUESE, '/login/')

    assert response.url == '/login/'
    assert response.cookies[settings.LANGUAGE_COOKIE_NAME].value == PORTUGUESE
    page = client.get('/login/').content.decode()
    assert '>Entrar</h1>' in page and 'Palavra-passe' in page
    assert not Profile.objects.exists()


@pytest.mark.django_db
def test_an_account_that_never_pressed_follows_this_browser(client):
    user = make_user()
    press(client, PORTUGUESE, '/login/')

    client.force_login(user)

    assert '>A seguir</h1>' in client.get('/').content.decode()
    # Nothing is saved on the account until it presses the switch itself.
    assert Profile.objects.get(user=user).language == ''


@pytest.mark.django_db
def test_the_account_s_choice_wins_over_the_browser_s(client):
    user = make_user(language='en')
    press(client, PORTUGUESE, '/login/')

    client.force_login(user)

    assert '>Up Next</h1>' in client.get('/').content.decode()


@pytest.mark.django_db
def test_a_new_account_can_press_it_before_choosing_its_time_zone():
    user = User.objects.create_user(username='new-friend', password='made-up-password')
    client = signed_in(user)

    response = press(client, PORTUGUESE, '/profile/')

    assert response.url == '/profile/'
    profile = Profile.objects.get(user=user)
    # Made here like on the Profile page: a new account still sees the welcome page after its time zone.
    assert profile.language == PORTUGUESE and not profile.welcome_seen
    assert 'Escolhe o teu fuso horário para continuar.' in client.get('/', follow=True).content.decode()


@pytest.mark.django_db
def test_an_unknown_language_is_refused_and_another_site_is_never_the_way_back():
    user = make_user()
    client = signed_in(user)

    assert press(client, 'fr').status_code == 400
    assert Profile.objects.get(user=user).language == ''
    assert press(client, PORTUGUESE, 'https://example.com/').url == '/'


@pytest.mark.django_db
def test_the_switch_only_takes_a_post():
    assert signed_in(make_user()).get('/language/').status_code == 405


# --- names stay, TMDB's words are translated -----------------------------------------------------------------


@pytest.mark.django_db
def test_names_stay_the_same_and_the_summary_genres_and_kind_are_in_portuguese():
    make_movie()
    client = signed_in(make_user(language=PORTUGUESE))

    page = client.get('/movie/500/').content.decode()

    assert '<h1>Made-up Movie</h1>' in page
    assert 'Um resumo em português.' in page and 'An English summary.' not in page
    assert '2020 · Filme · 1h 40min · Comédia' in page


@pytest.mark.django_db
def test_a_series_status_is_in_portuguese():
    series = Title.objects.create(
        kind='series', tmdb_id=600, title='Made-up Series', year='2019', status='Ended',
        genres=[{'id': 18, 'name': 'Drama'}], overview_pt='', episodes_refreshed_at=TODAY,
    )
    client = signed_in(make_user(language=PORTUGUESE))

    page = client.get('/series/600/').content.decode()

    assert '<h1>Made-up Series</h1>' in page
    assert '2019 · Série · Terminada · Drama' in page
    assert series.title == Title.objects.get(id=series.id).title


@pytest.mark.django_db
def test_with_no_portuguese_summary_the_english_one_shows():
    make_movie(overview_pt='')
    client = signed_in(make_user(language=PORTUGUESE))

    assert 'An English summary.' in client.get('/movie/500/').content.decode()


@pytest.mark.django_db
def test_in_english_the_summary_stays_english():
    make_movie()

    assert 'An English summary.' in signed_in(make_user()).get('/movie/500/').content.decode()


@pytest.mark.django_db
def test_an_older_title_gets_its_portuguese_summary_once_and_keeps_it(respx_mock, settings):
    settings.TMDB_API_KEY = 'made-up-key'
    make_movie(overview_pt=None)
    route = respx_mock.get('https://api.themoviedb.org/3/movie/500/translations').respond(json={'translations': [
        {'iso_639_1': 'pt', 'iso_3166_1': 'BR', 'data': {'overview': 'Um resumo do Brasil.'}},
        {'iso_639_1': 'pt', 'iso_3166_1': 'PT', 'data': {'overview': 'Um resumo de Portugal.'}},
    ]})
    client = signed_in(make_user(language=PORTUGUESE))

    first = client.get('/movie/500/').content.decode()
    second = client.get('/movie/500/').content.decode()

    assert 'Um resumo de Portugal.' in first and 'Um resumo de Portugal.' in second
    assert route.call_count == 1
    assert Title.objects.get(tmdb_id=500).overview_pt == 'Um resumo de Portugal.'


@pytest.mark.django_db
def test_when_tmdb_does_not_answer_the_english_summary_shows_and_it_is_asked_again_later(respx_mock, settings):
    settings.TMDB_API_KEY = 'made-up-key'
    make_movie(overview_pt=None)
    respx_mock.get('https://api.themoviedb.org/3/movie/500/translations').respond(status_code=500)

    page = signed_in(make_user(language=PORTUGUESE)).get('/movie/500/').content.decode()

    assert 'An English summary.' in page
    assert Title.objects.get(tmdb_id=500).overview_pt is None


@pytest.mark.django_db
def test_a_title_s_details_bring_the_portuguese_summary_in_the_same_call(respx_mock, settings):
    settings.TMDB_API_KEY = 'made-up-key'
    route = respx_mock.get('https://api.themoviedb.org/3/movie/700').respond(json={
        'id': 700, 'title': 'Made-up Film', 'overview': 'English.',
        'translations': {'translations': [{'iso_639_1': 'pt', 'iso_3166_1': 'PT', 'data': {'overview': 'Português.'}}]},
    })

    found = tmdb.get_title('movie', 700)

    assert found['title'] == 'Made-up Film'
    assert found['overview_pt'] == 'Português.'
    assert route.calls.last.request.url.params['append_to_response'] == 'translations'


def test_no_translation_from_portugal_means_an_empty_portuguese_summary():
    raw = {'translations': {'translations': [{'iso_639_1': 'pt', 'iso_3166_1': 'BR', 'data': {'overview': 'Brasil.'}}]}}

    assert tmdb._portuguese_overview(raw) == ''
    assert tmdb._portuguese_overview({}) is None


# --- dates and the countdown --------------------------------------------------------------------------------


def test_the_countdown_is_in_portuguese():
    today = datetime.date(2026, 12, 4)
    with translation.override(PORTUGUESE):
        labels = [releases.countdown_label(today + datetime.timedelta(days=days), today) for days in (0, 1, 3)]
    assert labels == ['hoje', 'amanhã', 'daqui a 3 dias']
    assert releases.countdown_label(today, today) == 'today'


@pytest.mark.django_db
def test_dates_are_in_portuguese():
    user = make_user(language=PORTUGUESE)
    Watch.objects.create(user=user, title=make_movie(), watched_on=datetime.date(2026, 12, 3))

    page = signed_in(user).get('/movies/history/').content.decode()

    assert 'Visto a 3 dez 2026' in page


@pytest.mark.django_db
def test_the_welcome_page_shows_the_pictures_in_its_own_language():
    english = signed_in(make_user('me')).get('/welcome/').content.decode()
    portuguese = signed_in(make_user('a-friend', language=PORTUGUESE)).get('/welcome/').content.decode()

    assert '/static/core/welcome/1-search.jpg' in english
    assert '/static/core/welcome/pt/1-search.jpg' in portuguese


def test_both_sets_of_welcome_pictures_are_in_the_project():
    folder = settings.BASE_DIR / 'core' / 'static' / 'core' / 'welcome'
    english = sorted(path.name for path in folder.glob('*.jpg'))

    assert english
    assert sorted(path.name for path in (folder / 'pt').glob('*.jpg')) == english


@pytest.mark.django_db
def test_the_tmdb_notice_stays_in_english_with_the_portuguese_under_it():
    page = ' '.join(signed_in(make_user(language=PORTUGUESE)).get('/about/').content.decode().split())

    assert 'This product uses the TMDB API but is not endorsed or certified by TMDB.' in page
    assert 'Este produto usa a API do TMDB, mas não é apoiado nem certificado pelo TMDB.' in page
    assert 'tmdb-logo.svg' in page and 'JustWatch' in page and 'TVmaze' in page


# --- the translation file -----------------------------------------------------------------------------------


def test_every_sentence_in_the_app_has_its_portuguese():
    # Fails when a sentence is added or changed in the code without its Portuguese: run
    # `uv run python manage.py translations` and fill in the empty msgstr lines (docs/running.md).
    in_the_code = {(message.context, message.id) for message in translations.sentences() if message.id}
    in_the_file = translations.portuguese()

    assert in_the_code == {(message.context, message.id) for message in in_the_file if message.id}
    assert translations.untranslated(in_the_file) == []


def test_the_file_django_reads_is_built_from_the_latest_portuguese():
    assert translations.MO_FILE.read_bytes() == translations.build_mo(translations.portuguese())
