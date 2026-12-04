"""Which language a page is in: English or Portuguese from Portugal (docs/language.md).

The EN | PT switch in the header saves the choice on the account when signed in, and always in this browser (a cookie),
so the login page knows it too. A page uses the account's choice, else this browser's, else English. The language is
never guessed from the browser's own settings.
"""

from django.conf import settings
from django.utils import translation

from .models import Profile

ENGLISH = 'en'
PORTUGUESE = 'pt-pt'

# Kept for a year, so the login page remembers it.
COOKIE_AGE = 365 * 24 * 60 * 60


def is_known(language):
    return language in dict(settings.LANGUAGES)


def language_of(request):
    """The language of this page: the account's saved choice, else the one pressed in this browser, else English."""
    if request.user.is_authenticated:
        saved = Profile.objects.filter(user=request.user).values_list('language', flat=True).first()
        if saved and is_known(saved):
            return saved
    pressed = request.COOKIES.get(settings.LANGUAGE_COOKIE_NAME, '')
    return pressed if is_known(pressed) else ENGLISH


def in_portuguese():
    """Whether the page being made now is in Portuguese."""
    return translation.get_language() == PORTUGUESE
