# Language: English or Portuguese

## What it does

- **EN | PT in the header,** right after About, on every page: the login page, the demo's Try the demo page and every page after signing in. The language in use is hot pink and bold, like the page you are on. Pressing the other one shows the same page again in that language. On a phone it moves up to the logo's row, at its right end, so the bar (which stays on screen while scrolling) does not get taller.
- **English is the default** for everyone: every new account and every visitor. The language is never guessed from the browser.
- **Portuguese is the Portuguese of Portugal** ("ecrã", "Pesquisar", "Guardar", "A ver"), not Brazil's.
- **What changes:** everything Couchlog writes itself (the menu, every page, button, message, error, pop-up, the welcome page and its pictures, About, the mood quiz), dates and the countdown ("4 dez 2026", "Dezembro de 2026", "hoje", "amanhã", "daqui a 3 dias"), and TMDB's summaries, genres and a series' status ("Comédia", "Terminada").
- **What never changes:** the names of movies, series and episodes. They stay exactly as TMDB gives them in English, in every list, page, calendar and search result. Streaming services keep their own names, and country names stay in English.
- **A summary with no Portuguese:** when TMDB has no summary from Portugal for a title, the English one shows. A Brazilian summary is not used.
- **TMDB's notice on About** stays in TMDB's own English words, with the Portuguese translation under it (my decision on card #147).
- **Where it is remembered:** pressed while signed in, it is saved on the account, so it follows you from the phone to the PC. It is also kept in this browser (a cookie, for a year), so the login page shows it before signing in. An account that never pressed it follows the browser's choice, else English. An account's own choice wins over the browser's.
- **Undo:** press the other language. Nothing else changes.

The words for the lists (my decisions on card #147): To Watch → Para ver, Watching → A ver, Finished → Terminadas, Dropped → Abandonadas, Up Next → A seguir, History → Histórico, News → Novidades, Calendar → Calendário, For you → Para ti, Search → Pesquisar, Profile → Perfil, About → Sobre, tags → etiquetas.

## How it works

- **The switch:** a small form in `base.html` that posts `language` (`en` or `pt-pt`) and `next` (the page it is on) to `/language/` (`set_language` in `core/views.py`, open without a login). It saves `language` on the account's `core_profile` row when signed in (making the row like the Profile page does, for a new account), always sets Django's language cookie, then goes back to `next` (only an address of this site, else Home). An unknown language is refused (400). Styles: `.language-switch` in `couchlog.css`.
- **Each page's language:** `LanguageMiddleware` (`core/middleware.py`, after the sign-in middlewares) picks the account's saved language, else the cookie, else English (`core/language.py`), switches Django to it for that page only, and sets `<html lang>` (`en` or `pt-PT`). Django's own `LocaleMiddleware` is not used, because it would guess from the browser. The Cloudflare "Cannot sign in" page follows the cookie.
- **Couchlog's own words:** every sentence is marked for translation (`{% translate %}` and `{% blocktranslate %}` in the templates, `gettext` in the Python code). The Portuguese is in `locale/pt_PT/LC_MESSAGES/django.po` (English and Portuguese side by side, readable without reading code); Django reads `django.mo`, built from it. Both are committed. Django's own words (month and weekday names, form errors) come from Django's Portuguese, which is Portugal's.
- **Dates:** the date formats are sentences too, so Portuguese has its own (`j b Y` gives "4 dez 2026"; the Calendar's headings say "Dezembro de 2026" and "Sexta-feira, 4").
- **TMDB's words:** genre names and a series' status are saved in English, as TMDB gives them; `core/tmdb_words.py` holds TMDB's short fixed lists of them, marked for translation, and the pages show them translated (a word TMDB adds later shows in English until it is added there). The kind of a title ("Filme", "Série") comes from there too.
- **Summaries:** `overview_pt` on `core_title` ([data-model.md](data-model.md)). TMDB sends the translations in the same call that already fetches a title's details when it is first saved (`append_to_response=translations` in `get_title` and `get_details`), so no extra call. A title saved before this card has it empty (`None`): the first time a Portuguese page or quiz card needs it, `core/summaries.py` asks TMDB once (`/movie/<id>/translations`) and saves it; when TMDB does not answer, the English one shows and it is asked again next time.
- **The welcome page's pictures:** a Portuguese set in `core/static/core/welcome/pt/`, taken by `scripts/welcome_screenshots.py` with `pt` ([welcome.md](welcome.md)).
- **Tests:** `core/tests/test_language.py`: English first; PT and back to EN; every main page in Portuguese; another account keeps its own; the choice follows the account to another browser; the login page's switch; the browser's choice for an account that never pressed; an unknown language; names unchanged; summary, genres, kind and status in Portuguese; the English summary when there is no Portuguese one; an older title asks TMDB once; dates and the countdown; the welcome pictures; the TMDB notice; and a test that fails if any sentence in the code has no Portuguese, or `django.mo` is out of date.

**Adding or changing a sentence:** see [running.md](running.md#translations).

**Known limits**
- Country names on "Where to watch" are in English ("Spain"); Portugal is the same in both.
- Time zone names stay as they are ("Europe/Lisbon").
- Django's admin page follows the language too, but was not checked.
