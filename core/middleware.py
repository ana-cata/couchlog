from django.conf import settings
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import translation
from django.utils.cache import add_never_cache_headers
from django.utils.translation import gettext as _

from .cloudflare_access import (
    TOKEN_HEADER,
    SignInRefused,
    account_for,
    on_cloudflare_address,
    verified_email,
)
from .language import language_of
from .models import Profile


class NeverCacheMiddleware:
    """Tells the browser not to keep a copy of any page.

    The buttons on a title's page change it in place, so the list I opened it from is out of date by the time I press
    Back. With a copy kept, the browser shows that old list; without one it asks again and shows what is true now.
    The CSS, logo and htmx are served by WhiteNoise before this runs, so they stay cacheable.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        add_never_cache_headers(response)
        return response


class CloudflareSignInMiddleware:
    """On the Cloudflare address, the person is whoever Cloudflare's token says, on every request.

    Couchlog keeps no login of its own there, so a shared browser cannot stay in the wrong account. Any other address
    is left alone and the token header is not even read there, so a made-up header at home does nothing.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not on_cloudflare_address(request):
            return self.get_response(request)

        try:
            if request.path.startswith(reverse('admin:index')):
                raise SignInRefused(_('The admin page only opens from the home address.'))
            request.user = account_for(verified_email(request.headers.get(TOKEN_HEADER, '')))
        except SignInRefused as refused:
            # Nobody is signed in, so the page is in this browser's language (LanguageMiddleware has not run yet).
            with translation.override(language_of(request)):
                return render(request, 'core/sign_in_refused.html', {'message': refused.message}, status=refused.status)

        # The username and password form is not used here, and someone with a token is already in.
        if request.path == reverse('login'):
            return redirect('home')
        return self.get_response(request)


class DemoMiddleware:
    """In the public demo, /admin/ does not exist: every address under it is "not found", for everyone.

    Outside the demo it does nothing.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if settings.DEMO_MODE and request.path.startswith(reverse('admin:index')):
            raise Http404
        return self.get_response(request)


class LanguageMiddleware:
    """Makes each page in the account's language, else this browser's, else English (core/language.py).

    The language is switched back off after the page is made, so nothing outside a page (the daily task, a test) is
    left in Portuguese by the page before it.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        language = language_of(request)
        translation.activate(language)
        request.LANGUAGE_CODE = language
        try:
            response = self.get_response(request)
        finally:
            translation.deactivate()
        response.headers.setdefault('Content-Language', language)
        return response


class FirstStepsMiddleware:
    """A new account's first steps: the Profile page until it has chosen a time zone, then the welcome page once.

    Profile and Log out are always open, and the welcome page too, so a new account is never stuck in a loop.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.user.is_authenticated and request.path not in (
            reverse('profile'),
            reverse('logout'),
            reverse('welcome'),
            reverse('set_language'),
        ):
            timezone, welcome_seen = (
                Profile.objects.filter(user=request.user).values_list('timezone', 'welcome_seen').first() or ('', False)
            )
            if not timezone:
                messages.info(request, _('Choose your time zone to continue.'))
                return redirect('profile')
            if not welcome_seen:
                return redirect('welcome')
        return self.get_response(request)
