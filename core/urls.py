from django.urls import path, register_converter
from django.views.generic import RedirectView

from . import views


class KindConverter:
    """Lets an address say which kind of title it is: only 'movie' or 'series'."""

    regex = 'movie|series'

    def to_python(self, value):
        return value

    def to_url(self, value):
        return value


register_converter(KindConverter, 'kind')

urlpatterns = [
    path('', views.home, name='home'),
    path('search/', views.search, name='search'),
    path('search/suggestions/', views.search_suggestions, name='search_suggestions'),
    path('search/suggestions/show-others/', views.suggestions_show_others, name='suggestions_show_others'),
    path('search/suggestions/show-others/undo/', views.suggestions_show_others_undo, name='suggestions_show_others_undo'),
    path('mood/', views.mood_quiz, name='mood_quiz'),
    path('mood/answer/', views.mood_answer, name='mood_answer'),
    path('mood/add/', views.mood_add, name='mood_add'),
    path('movies/', views.movies, name='movies'),
    path('movies/history/', views.history, name='history'),
    path('series/', views.series, name='series'),
    path('series/watching/', views.series_watching, name='series_watching'),
    path('series/finished/', views.series_finished, name='series_finished'),
    path('series/dropped/', views.series_dropped, name='series_dropped'),
    path('series/drop/', views.series_drop, name='series_drop'),
    path('series/bring-back/', views.series_bring_back, name='series_bring_back'),
    path('series/remove-all/', views.series_remove_all, name='series_remove_all'),
    path('series/remove-all/undo/', views.series_remove_all_undo, name='series_remove_all_undo'),
    path('calendar/', views.calendar, name='calendar'),
    # The addresses these two screens had before they moved into Movies, so old bookmarks still work.
    path('to-watch/', RedirectView.as_view(pattern_name='movies')),
    path('history/', RedirectView.as_view(pattern_name='history')),
    # The buttons serve both sections, so they keep their addresses.
    path('to-watch/removed/', views.to_watch_removed, name='to_watch_removed'),
    path('to-watch/add/', views.to_watch_add, name='to_watch_add'),
    path('to-watch/collect/', views.to_watch_collect, name='to_watch_collect'),
    path('to-watch/remove/', views.to_watch_remove, name='to_watch_remove'),
    path('to-watch/undo/', views.to_watch_undo, name='to_watch_undo'),
    path('rating/save/', views.rating_save, name='rating_save'),
    path('tags/create/', views.tag_create, name='tag_create'),
    path('tags/rename/', views.tag_rename, name='tag_rename'),
    path('tags/delete/', views.tag_delete, name='tag_delete'),
    path('tags/add/', views.tag_add, name='tag_add'),
    path('tags/remove/', views.tag_remove, name='tag_remove'),
    path('watched/add/', views.watched_add, name='watched_add'),
    path('watched/episode/add/', views.episode_watched_add, name='episode_watched_add'),
    path('watched/season/add/', views.season_watched_add, name='season_watched_add'),
    path('watched/season/remove/', views.season_watched_remove, name='season_watched_remove'),
    path('watched/season/again/', views.season_watched_again, name='season_watched_again'),
    path('watched/season/again/remove/', views.season_watched_again_remove, name='season_watched_again_remove'),
    path('watched/up-to/add/', views.episodes_watched_up_to, name='episodes_watched_up_to'),
    path('watched/remove/', views.watched_remove, name='watched_remove'),
    path('<kind:kind>/<int:tmdb_id>/', views.title, name='title'),
    path('<kind:kind>/<int:tmdb_id>/where-to-watch/', views.where_to_watch, name='where_to_watch'),
    path('language/', views.set_language, name='set_language'),
    path('about/', views.about, name='about'),
    path('welcome/', views.welcome, name='welcome'),
    path('profile/', views.profile, name='profile'),
    path('login/', views.login, name='login'),
    # Only in the public demo (docs/demo.md); "not found" everywhere else.
    path('demo/start/', views.demo_start, name='demo_start'),
    path('logout/', views.LogoutView.as_view(), name='logout'),
]
