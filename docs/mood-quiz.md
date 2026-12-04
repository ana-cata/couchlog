# Mood quiz: What to watch now

## What it does

- **What it is for:** finding what you feel like watching **right now**. It is not about your long-term taste: the swipes only shape this one round and are forgotten after it.
- **The way in:** the small **What should I watch?** button at the top of [Home](home.md) opens **What to watch now** (`/mood/`).
- **Start:** "Movie" or "Series". After that the two never mix.
- **The cards, one at a time:** poster, name, then one line with the year, the length (a movie's length, or a series' episode length, like "30 min episodes") and up to 2 genres (like "2010 · 2h 28min · Drama, Thriller"), and TMDB's summary cut to 3 lines. On a phone the card and its buttons fit on the screen without scrolling.
  - **✓** at the top of the poster: the title is on your To Watch list.
  - **+** in the same place: a **new title** (not watched, not on To Watch, not dropped, not rated). Pressing + puts it on your To Watch list at once, counts as the strongest yes, and shows the next card with "Added … to your To Watch list.".
- **The answers:** swipe the card (it follows the finger), press the buttons under it, or use the arrow keys:
  - right / **Yes**: yes
  - up / **Unsure**: unsure
  - left / **Not now**: not now
  - down / **Done**: I'm done, show me the results
- **How the swipe feels:** a swipe counts once the card has moved 80 pixels, or a quick flick of 30 pixels or more. While you drag, the button the card would press lights up hot pink (like under the mouse). Let go too soon and the card springs back to its place; swiped (or answered with an arrow key), it flies off the screen that way and fades, and the next card comes in softly. With "reduce motion" on in the phone or computer, nothing flies or springs.
- **The quiz in the middle of the screen:** whenever a card shows, the page scrolls so the quiz sits in the middle of the space below the bar at the top, so nothing above it (the demo's line, the title) pushes the summary or the buttons off a phone's screen. On a page too short to scroll that far, it stops at the end, which still shows the whole quiz.
- **Which card comes next:** the title from your list that fits your answers best. Every 5th card from your list is instead the one the quiz knows least about, to test something new. **New titles** come on cards 3 and 6, then every 2nd card from card 7 on (8, 10, 12…). The new titles take turns: a **popular** one that fits your answers, a **best-rated** one that fits them, and one **trending** on TMDB this week, then again. When your list has nothing left, every card is new. A title watched, dropped or already shown in this round never comes.
- **Results: New ideas.** Up to 5 new titles that fit the mood, best first: the new ones you said yes, unsure or + to, then (if fewer than 5) new ones from TMDB, from the same three lists in turn. **Titles from your own list never come** (my decision on the card), and neither does one you said "not now" to. A title you added with + is there with its ✓: press the ✓ to take it off your list again. + on another one adds it. **Start again** goes back to the start.
- **An empty To Watch list:** the quiz still works, with new titles only.
- **What it changes:** only +. The swipes are not saved anywhere, and they do not change the "For you" suggestions on [Search](search.md).
- **Undo:** there is no Undo button in the quiz (my decision on the card). A title added with + is taken off from the results (its ✓), or later from the To Watch list, like any other title.
- **TMDB not answering:** a friendly line, and the cards come from your list; with nothing left on it, the results. The results then show what the quiz already showed, with the line.

## How it works

**Pages and buttons**

| Address | What | Needs login |
|---|---|---|
| `/mood/` | The start: "Movie or series?" | Yes |
| `/mood/answer/` | Each answer, the start's two buttons and "Done" (POST only). Sends `kind`, `answers` (all answers so far), `card` (the card answered) and `answer` (`yes`, `unsure`, `no` or `done`). Answers with the next card, or the results | Yes |
| `/mood/add/` | + on a new card (POST only): puts `card` on To Watch, then like an answer `add`. Counts as a change in the demo | Yes |

The results' + and ✓ are the To Watch button of Search (`/to-watch/add/`, `/to-watch/remove/`).

**Nothing is stored for the quiz.** No table, no session. The page sends every answer so far back with the next one, as text like `603:yes,27205:no` (`parse` in `core/mood.py`), and the server works the mood out again from it each time. Only titles saved in our own database of the chosen kind count, so a made-up number counts for nothing. Reloading the page starts again.

**The points** (`core/mood.py`, no web page in it)
- **Traits** are For you's (`core/taste.py`): genres, decade, themes (TMDB keywords, without the "based on…" kind), director or creator, main actors; plus the **length**: short is under **100 minutes** for a movie and under **30 minutes** a series' episode (`SHORT_UNDER`), long from there.
- **Each answer gives points to every trait of its card** (`ANSWERS`): + **2**, yes **1**, unsure **0.5**, not now **−1**.
- **A title's score** adds up the points of its traits, each times what that kind of trait counts (For you's `TRAIT_POINTS`: director or creator 3, actor 1.5, theme 1, genre 1, decade 0.5; length 1).
- **The next card** (`next_card`): a new title on its turn (`is_new_turn`); else the list title with the best score (a tie to the lower TMDB number), or on every 5th card the one with the fewest traits the answers have touched (`TRY_SOMETHING_ELSE_EVERY`).
- **List cards** (`my_cards`): this account's To Watch titles of the kind, minus any with a watch, any dropped, and any already shown.

**New titles from TMDB**
- Asked only when a new card or the results need one. Three lists take turns, one title each (`_found_new`):
  1. **popular:** `discover_popular` (most popular first) for each of the (up to 3) traits with the most points that TMDB can look for (a genre, a theme, or for movies a director or actor), then the most popular of all;
  2. **best rated:** `discover_rated` (best rated first) for the same traits;
  3. **trending:** TMDB's trending list of the week.
- Both discover lists keep only titles with enough votes (200 for a movie, 100 for a series), so an unreleased title with no votes never comes. A list that runs out is skipped. Before anything has points, the best-rated list is empty, so it is the most popular of all and the trending ones.
- **Whose turn:** the cards go on where they left off. The number of new titles already shown in the round says which list gives the next one (`turn`), so the 1st new card is popular, the 2nd best rated, the 3rd trending, the 4th popular again. The results start with popular.
- Left out: watched, on To Watch, dropped or rated (`_left_out` of `core/suggestions.py`), and anything shown in this round.
- A new card is saved in our own database with its details (`_saved_with_details`, design rule 6): one TMDB call for the list, one for the title the first time anyone sees it. A series' episode length now comes with its details (`get_details` in `core/tmdb.py`). The results' extra titles from TMDB are not saved until + is pressed.
- + also collects the title's Calendar dates, like the To Watch button: a movie's at once, a series' right after the page shows (`to_watch_collect`).

**The card's line** (`_card_line` in `core/views.py`): year, length and the first 2 of TMDB's genres (`CARD_GENRES`), each left out when unknown.

**Files:** `core/mood.py` (the points), `mood_quiz`, `mood_answer`, `mood_add` and `_mood_step` in `core/views.py`, `core/templates/core/mood.html`, `core/static/core/mood.js` (the swipe, the arrow keys and the scroll to the quiz), and the `.mood-*` styles in `couchlog.css`. Every answer is a normal form, so the quiz works without JavaScript (buttons only); with htmx only the quiz part of the page changes.

**Tests:** `core/tests/test_mood.py`: the points of each answer, short and long, the order of new cards, the three lists taking turns, the next card following the points, every 5th card, new titles by the best trait, never a watched, listed, dropped, rated or shown title, movies and series apart, another account's list never used, an empty list, TMDB failing, the results, ✓ and +, + then taking it off, the swipes saving nothing, a made-up card, the card's line with its genres, and two real-browser runs (arrow keys, a drag, +, the results; and the quiz scrolled into view with something tall above it, the button lighting up during a drag, a drag brought back answering nothing, and a short flick answering). `core/tests/test_security.py` covers the three addresses.

**Known limits**
- Reloading the page (or going back) starts the quiz again.
- Without JavaScript, + on the results reloads the start page with a message.
- TMDB often has no episode length for a series, so many series cards show no length and have no length trait.
- Before any answer has points, the new titles are the most popular and trending ones, which may not fit at all.
- A trending title is not chosen by your answers: it is there to show what is popular now.
