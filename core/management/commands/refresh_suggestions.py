from zoneinfo import ZoneInfo

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from core import tmdb
from core.models import Profile
from core.suggestions import find_candidates

KINDS = ('movie', 'series')


def _today(user):
    """Today in the account's own time zone (UTC when it has none)."""
    zone = Profile.objects.filter(user=user).values_list('timezone', flat=True).first() or 'UTC'
    return timezone.now().astimezone(ZoneInfo(zone)).date()


class Command(BaseCommand):
    help = (
        'Find the "For you" candidates of every account, movies and series apart: the titles that share its favourite '
        'genres, themes and people, best rated first on TMDB. The details of its own titles and of the candidates are '
        'asked from TMDB once and saved. An account with too few ratings and watches is skipped.'
    )

    def handle(self, *args, **options):
        failed = 0
        for user in User.objects.order_by('id'):
            today = _today(user)
            for kind in KINDS:
                try:
                    found = find_candidates(user, kind, today)
                except tmdb.TmdbError as problem:
                    failed += 1
                    self.stderr.write(f'Could not find {kind} suggestions for {user}: {problem}')
                    continue
                if found is None:
                    self.stdout.write(f'{user}: too few {kind} signals yet, skipped.')
                else:
                    self.stdout.write(f'{user}: {found} {kind} candidate{"" if found == 1 else "s"}.')
        if failed:
            # A non-zero exit, so whatever runs this on a schedule can tell something went wrong.
            raise CommandError(f'{failed} list{"" if failed == 1 else "s"} could not be refreshed. Run the command again later.')
