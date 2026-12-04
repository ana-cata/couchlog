"""Server-side calls to TMDB. The key is read from the settings and never leaves the server."""

import datetime

import httpx
from django.conf import settings
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

TMDB_BASE_URL = 'https://api.themoviedb.org/3'
# Posters are public pictures: the browser loads them from here directly, with no key.
IMAGE_BASE_URL = 'https://image.tmdb.org/t/p/w342'
# Banners (the wide pictures, shown in the News section) are public too.
BACKDROP_BASE_URL = 'https://image.tmdb.org/t/p/w780'


class TmdbError(Exception):
    """A TMDB problem, with a message that is fine to show to the user."""


class TmdbNotFound(TmdbError):
    """TMDB has no title with that ID."""


def _get(path, query=None):
    api_key = settings.TMDB_API_KEY
    if not api_key:
        raise TmdbError(_('TMDB_API_KEY is not set. Put your TMDB key in the .env file (see .env.example).'))
    if settings.DEMO_MODE:
        # Every request counts toward the demo's hourly limit, and is refused past it (core/demo.py).
        from .demo import use_tmdb_request

        use_tmdb_request()

    # TMDB hands out two kinds of credential. The long "read access token" (starts with eyJ)
    # goes in a header; the short "API key" goes in the query string.
    headers = {}
    params = dict(query or {})
    if api_key.startswith('eyJ'):
        headers['Authorization'] = f'Bearer {api_key}'
    else:
        params['api_key'] = api_key

    try:
        response = httpx.get(TMDB_BASE_URL + path, headers=headers, params=params, timeout=10)
    except httpx.HTTPError:
        raise TmdbError(_('Could not reach TMDB. Check the internet connection and try again.')) from None

    if response.status_code == 401:
        raise TmdbError(_('TMDB did not accept the key. Check TMDB_API_KEY in the .env file.'))
    if response.status_code == 404:
        raise TmdbNotFound(_('TMDB does not have that title.'))
    if response.status_code != 200:
        raise TmdbError(_('TMDB answered with an error (code %(code)s). Try again later.') % {'code': response.status_code})
    return response.json()


def get_configuration():
    """TMDB's settings (for example where the poster images live). A cheap call to test the key."""
    return _get('/configuration')


def _backdrop_url(raw):
    """The address of the banner in one TMDB movie or series, or empty when TMDB has none."""
    backdrop_path = raw.get('backdrop_path')
    return f'{BACKDROP_BASE_URL}{backdrop_path}' if backdrop_path else ''


def _genres(raw):
    """The genres in one TMDB movie or series, in TMDB's order, like [{'id': 18, 'name': 'Drama'}]. Empty when it has none."""
    return [{'id': genre['id'], 'name': genre['name']} for genre in raw.get('genres') or []]


def _portuguese_overview(raw):
    """The summary in Portuguese from Portugal from TMDB's `translations` of a title: empty when TMDB has none, and
    None when the translations were not asked for (a search result, a list)."""
    if 'translations' not in raw:
        return None
    for translation in (raw.get('translations') or {}).get('translations') or []:
        if translation.get('iso_639_1') == 'pt' and translation.get('iso_3166_1') == 'PT':
            return ((translation.get('data') or {}).get('overview') or '').strip()
    return ''


def get_portuguese_overview(kind, tmdb_id):
    """A title's summary in Portuguese from Portugal, or empty when TMDB has none. Nothing is saved."""
    path = f'/movie/{tmdb_id}/translations' if kind == 'movie' else f'/tv/{tmdb_id}/translations'
    return _portuguese_overview({'translations': _get(path)})


def _title_from(raw, kind):
    """The few fields we show, from one TMDB movie or series. `kind` is 'movie' or 'series'."""
    if kind == 'movie':
        name, date = raw.get('title'), raw.get('release_date')
    else:
        name, date = raw.get('name'), raw.get('first_air_date')
    poster_path = raw.get('poster_path')
    return {
        'kind': kind,
        'tmdb_id': raw['id'],
        'title': name or '',
        # TMDB dates look like 2010-07-16, or are empty. The year is used as given.
        'year': (date or '')[:4],
        'poster_url': f'{IMAGE_BASE_URL}{poster_path}' if poster_path else '',
        'backdrop_url': _backdrop_url(raw),
        'overview': raw.get('overview') or '',
        # Only a title's own details have it (they ask TMDB for the translations too): None anywhere else.
        'overview_pt': _portuguese_overview(raw),
        # A movie's runtime in minutes. Only a movie's own details have it: not a search result, not a series.
        'runtime': raw.get('runtime') or None,
        # Only a title's own details have the genres: a search result has just their numbers.
        'genres': _genres(raw),
    }


def search(query):
    """Movies and series that match the text. Nothing is saved. Only the first page of results."""
    kinds = {'movie': 'movie', 'tv': 'series'}  # TMDB also returns people, which we skip
    data = _get('/search/multi', {'query': query})
    return [
        _title_from(raw, kinds[raw['media_type']])
        for raw in data.get('results', [])
        if raw.get('media_type') in kinds
    ]


def discover(kind, genre_ids):
    """The most popular movies or series (`kind` is 'movie' or 'series') in any of the given genres, first page only.

    `genre_ids` are TMDB's own genre numbers, which are not the same for movies and series. Nothing is saved.
    """
    path = '/discover/movie' if kind == 'movie' else '/discover/tv'
    # A pipe between genre numbers means "any of them" (a comma would mean "all of them").
    query = {'with_genres': '|'.join(str(genre_id) for genre_id in genre_ids), 'sort_by': 'popularity.desc'}
    return [_title_from(raw, kind) for raw in _get(path, query).get('results', [])]


# The fewest votes a title needs on TMDB to be a "For you" candidate, so a title rated 10 by three people is not first.
MIN_VOTES = {'movie': 200, 'series': 100}


def discover_rated(kind, filters):
    """Movies or series that match `filters` (TMDB's own, like {'with_keywords': '4565|9715'}), the best rated first
    among those with enough votes, first page only. Never sorted by popularity. Nothing is saved."""
    path = '/discover/movie' if kind == 'movie' else '/discover/tv'
    query = {**filters, 'sort_by': 'vote_average.desc', 'vote_count.gte': MIN_VOTES[kind]}
    return [_title_from(raw, kind) for raw in _get(path, query).get('results', [])]


def discover_popular(kind, filters):
    """Movies or series that match `filters` (TMDB's own, like {'with_genres': '18'}; empty for any), the most popular
    first among those with enough votes (so not an unreleased title with no votes yet), first page only. Nothing is
    saved."""
    path = '/discover/movie' if kind == 'movie' else '/discover/tv'
    query = {**filters, 'sort_by': 'popularity.desc', 'vote_count.gte': MIN_VOTES[kind]}
    return [_title_from(raw, kind) for raw in _get(path, query).get('results', [])]


def _named(items):
    return [{'id': item['id'], 'name': item.get('name') or ''} for item in items or [] if item.get('id')]


# How many of a title's actors are kept: the first ones in TMDB's own order.
MAIN_CAST = 5


def get_details(kind, tmdb_id):
    """One movie or series with what the "For you" suggestions compare: the fields of `get_title` (and for a series
    its typical episode length), plus `keywords`, `makers` (a movie's directors, a series' creators) and `cast` (the
    first 5 actors). One call: the keywords, the credits and the translations come with the title
    (`append_to_response`). Nothing is saved."""
    path = f'/movie/{tmdb_id}' if kind == 'movie' else f'/tv/{tmdb_id}'
    raw = _get(path, {'append_to_response': 'keywords,credits,translations'})
    credits = raw.get('credits') or {}
    cast = sorted(credits.get('cast') or [], key=lambda person: person.get('order', 0))[:MAIN_CAST]
    if kind == 'movie':
        keywords = (raw.get('keywords') or {}).get('keywords')
        makers = [person for person in credits.get('crew') or [] if person.get('job') == 'Director']
    else:
        keywords = (raw.get('keywords') or {}).get('results')
        makers = raw.get('created_by')
    title = _title_from(raw, kind)
    if kind == 'series':
        # A series' length is its typical episode (the mood quiz shows it): TMDB's own, else its last episode's.
        lengths = raw.get('episode_run_time') or [(raw.get('last_episode_to_air') or {}).get('runtime')]
        title['runtime'] = lengths[0] or None
    return {
        **title,
        'keywords': _named(keywords),
        'makers': _named(makers),
        'cast': _named(cast),
    }


def trending(kind):
    """The movies or series (`kind` is 'movie' or 'series') that are trending on TMDB this week, first page only.
    Nothing is saved."""
    path = '/trending/movie/week' if kind == 'movie' else '/trending/tv/week'
    return [_title_from(raw, kind) for raw in _get(path).get('results', [])]


def _day(text):
    """A TMDB date such as 2011-04-17 as a date, or None when TMDB has none (or it makes no sense)."""
    try:
        return datetime.date.fromisoformat(text or '')
    except ValueError:
        return None


# TMDB adds at most 20 extra parts to one answer (append_to_response), so up to 20 seasons come in one call.
SEASONS_PER_CALL = 20


def get_series_episodes(tmdb_id):
    """A series' status, IMDb id, banner, genres and every one of its episodes, specials included. Nothing is saved.

    One call gives the status, the IMDb id, the banner and the genres and lists the seasons. Then the seasons come up
    to 20 at a time, added to the series' own answer (`append_to_response=season/1,season/2,...`), so most series take
    two calls in all instead of one call per season.
    """
    series = _get(f'/tv/{tmdb_id}', {'append_to_response': 'external_ids'})
    numbers = [season['season_number'] for season in series.get('seasons', [])]
    seasons = {}
    for start in range(0, len(numbers), SEASONS_PER_CALL):
        batch = numbers[start:start + SEASONS_PER_CALL]
        data = _get(f'/tv/{tmdb_id}', {'append_to_response': ','.join(f'season/{number}' for number in batch)})
        for number in batch:
            # A season TMDB lists but has no details for is left out of the answer: skip it, keep the others.
            if data.get(f'season/{number}'):
                seasons[number] = data[f'season/{number}']
    episodes = []
    for number, data in seasons.items():
        for raw in data.get('episodes', []):
            episodes.append({
                'tmdb_id': raw['id'],
                'season_number': raw.get('season_number', number),
                'episode_number': raw['episode_number'],
                'name': raw.get('name') or '',
                'air_date': _day(raw.get('air_date')),
                'runtime': raw.get('runtime') or None,
            })
    return {
        'status': series.get('status') or '',
        'imdb_id': (series.get('external_ids') or {}).get('imdb_id') or '',
        'backdrop_url': _backdrop_url(series),
        'genres': _genres(series),
        'episodes': episodes,
    }


# TMDB's numbers for the kinds of release in a movie's list of release dates: 1 is a premiere (an event, not
# counted), 2 and 3 are in cinemas (limited and wide), 4 is streaming (digital), 5 is a disc, 6 is TV.
CINEMA_RELEASES = (2, 3)
DIGITAL_RELEASE = 4


def get_movie_releases(tmdb_id):
    """The earliest cinema release and the earliest streaming (digital) release of a movie in any country, and its
    banner, runtime and genres.

    Returns {'cinema': moment or None, 'streaming': moment or None, 'backdrop_url': address or '', 'runtime': minutes
    or None, 'genres': a list}, None when TMDB lists no such release or has no runtime. A moment looks like
    2024-04-15T00:00:00.000Z in TMDB's answer (midnight UTC), and so it is here. One call gives it all: the release
    dates are asked along with the movie itself. Nothing is saved.
    """
    data = _get(f'/movie/{tmdb_id}', {'append_to_response': 'release_dates'})
    earliest = {
        'cinema': None,
        'streaming': None,
        'backdrop_url': _backdrop_url(data),
        'runtime': data.get('runtime') or None,
        'genres': _genres(data),
    }
    for country in (data.get('release_dates') or {}).get('results', []):
        for release in country.get('release_dates', []):
            kind = release.get('type')
            if kind in CINEMA_RELEASES:
                name = 'cinema'
            elif kind == DIGITAL_RELEASE:
                name = 'streaming'
            else:
                continue
            try:
                moment = datetime.datetime.fromisoformat(release.get('release_date') or '')
            except ValueError:
                continue  # an entry with no date, or one that makes no sense: skip it, keep the others
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=datetime.UTC)
            if earliest[name] is None or moment < earliest[name]:
                earliest[name] = moment
    return earliest


# How a title's page groups the streaming services, in this order, and which of TMDB's lists go in each group.
# TMDB's "flatrate" is a subscription; "ads" is free with ads, shown with the free ones.
WATCH_GROUPS = (
    (gettext_lazy('Stream'), ('flatrate',)),
    (gettext_lazy('Rent'), ('rent',)),
    (gettext_lazy('Buy'), ('buy',)),
    (gettext_lazy('Free'), ('free', 'ads')),
)


def get_watch_providers(kind, tmdb_id, country):
    """The streaming services that have a movie or series in one country (a two-letter code like 'PT'). The data comes
    from JustWatch, which must be credited (the About page does).

    Returns [{'label': 'Stream', 'names': ['Netflix', ...]}, ...] with only the groups that have a service, or None
    when TMDB lists none in that country. Nothing is saved: services change every month.
    """
    path = f'/movie/{tmdb_id}/watch/providers' if kind == 'movie' else f'/tv/{tmdb_id}/watch/providers'
    found = (_get(path).get('results') or {}).get(country) or {}
    groups = []
    for label, keys in WATCH_GROUPS:
        names = []
        for key in keys:
            for provider in sorted(found.get(key) or [], key=lambda provider: provider.get('display_priority', 0)):
                name = provider.get('provider_name') or ''
                if name and key == 'ads':
                    name += ' ' + _('(with ads)')
                if name and name not in names:
                    names.append(name)
        if names:
            groups.append({'label': label, 'names': names})
    return groups or None


def get_title(kind, tmdb_id):
    """One movie or series from TMDB, with its summary in Portuguese (in the same call). Nothing is saved."""
    path = f'/movie/{tmdb_id}' if kind == 'movie' else f'/tv/{tmdb_id}'
    return _title_from(_get(path, {'append_to_response': 'translations'}), kind)
