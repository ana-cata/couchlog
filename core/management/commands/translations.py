"""`uv run python manage.py translations`: brings the Portuguese file up to date with the code (docs/running.md).

1. Finds every sentence marked for translation in the pages (templates) and the Python code.
2. Adds the new ones to locale/pt_PT/LC_MESSAGES/django.po with an empty Portuguese line, keeps the ones already
   translated, and drops the ones no longer in the code.
3. Builds django.mo, the file Django reads, from django.po. Both are committed, so the Pi and the demo need nothing.

It uses Babel (a development tool only, installed with the tests), so it works the same on Windows and on Linux without
GNU gettext, which Django's own `makemessages` and `compilemessages` need. The pages are read the way `makemessages`
reads them: Django turns each template into Python-like text (`templatize`) and Babel reads that.
"""

import io
import sys
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils.translation.template import templatize

FOLDER = Path(settings.BASE_DIR) / 'locale' / 'pt_PT' / 'LC_MESSAGES'
PO_FILE = FOLDER / 'django.po'
MO_FILE = FOLDER / 'django.mo'

HEADER = (
    '# Couchlog in Portuguese from Portugal: each English sentence (msgid) and its Portuguese (msgstr).\n'
    '# Made and updated by `uv run python manage.py translations` (docs/running.md); only the msgstr lines are\n'
    '# written by hand.'
)
FIXED_DATE = datetime(2026, 12, 4, tzinfo=UTC)

# The names our code marks sentences with, and which of their arguments are the sentence, its plural and its context.
KEYWORDS = {
    '_': None,
    'gettext': None,
    'gettext_lazy': None,
    'gettext_noop': None,
    'ngettext': (1, 2),
    'ngettext_lazy': (1, 2),
    'pgettext': ((1, 'c'), 2),
    'pgettext_lazy': ((1, 'c'), 2),
    'npgettext': ((1, 'c'), 2, 3),
    'npgettext_lazy': ((1, 'c'), 2, 3),
    # TMDB's genre and status names (core/tmdb_words.py).
    'pgettext_noop': ((1, 'c'), 2),
}


def _sources():
    """The files to read: the pages and the Python code of the app and its settings, never the tests or migrations."""
    root = Path(settings.BASE_DIR)
    templates = sorted((root / 'core' / 'templates').rglob('*.html'))
    code = sorted([*(root / 'core').rglob('*.py'), *(root / 'config').glob('*.py')])
    code = [path for path in code if not {'tests', 'migrations'} & set(path.parts)]
    return [(path, True) for path in templates] + [(path, False) for path in code]


def sentences():
    """Every sentence marked for translation, as a Babel catalog with no Portuguese (a template)."""
    from babel.messages.catalog import Catalog
    from babel.messages.extract import extract

    found = Catalog(project='Couchlog', fuzzy=False)
    root = Path(settings.BASE_DIR)
    for path, is_template in _sources():
        text = path.read_text(encoding='utf-8')
        if is_template:
            # Python-like, but with the page's indentation, which Python's reader refuses: each line starts flush.
            text = '\n'.join(line.lstrip() for line in templatize(text, origin=str(path)).splitlines())
        where = path.relative_to(root).as_posix()
        for lineno, message, comments, context in extract(
            'python', io.BytesIO(text.encode('utf-8')), keywords=KEYWORDS, options={'encoding': 'utf-8'}
        ):
            found.add(message, locations=[(where, lineno)], context=context)
    return found


def portuguese():
    """The Portuguese file as it is now, or an empty one."""
    from babel.messages.catalog import Catalog
    from babel.messages.pofile import read_po

    if PO_FILE.exists():
        with PO_FILE.open('rb') as file:
            return read_po(file, locale='pt_PT')
    return Catalog(locale='pt_PT', project='Couchlog', fuzzy=False)


def untranslated(catalog):
    """The sentences in a catalog with no Portuguese yet (or a plural with a form missing)."""
    missing = []
    for message in catalog:
        if not message.id:
            continue  # the header
        strings = message.string if isinstance(message.string, tuple) else (message.string,)
        if message.fuzzy or not all(strings):
            missing.append(message.id)
    return missing


def build_mo(catalog):
    """The bytes of django.mo for a catalog."""
    from babel.messages.mofile import write_mo

    out = io.BytesIO()
    write_mo(out, catalog)
    return out.getvalue()


class Command(BaseCommand):
    help = 'Bring the Portuguese translation file up to date with the code, then build the file Django reads.'

    def handle(self, *args, **options):
        from babel.messages.pofile import write_po

        # The Windows console cannot show every character (like −): those print as ? instead of stopping the command.
        if hasattr(sys.stdout, 'reconfigure'):
            sys.stdout.reconfigure(errors='replace')

        catalog = portuguese()
        catalog.fuzzy = False
        # Two forms, one and more than one ("1 dia", "2 dias"), as Django's own Portuguese has; Babel would add a third.
        catalog._num_plurals, catalog._plural_expr = 2, '(n != 1)'
        # A fixed header, so running the command again changes nothing unless a sentence changed.
        catalog.header_comment = HEADER
        catalog.creation_date = catalog.revision_date = FIXED_DATE
        catalog.version, catalog.last_translator, catalog.language_team = '1', '', ''
        catalog.msgid_bugs_address = ''
        # No guessing from similar sentences: a new sentence starts empty, so it is translated on purpose.
        catalog.update(sentences(), no_fuzzy_matching=True)
        catalog.creation_date = FIXED_DATE  # `update` sets it to now
        FOLDER.mkdir(parents=True, exist_ok=True)
        with PO_FILE.open('wb') as file:
            # File names without line numbers, so moving a sentence in the code does not change this file.
            write_po(file, catalog, width=120, include_lineno=False, ignore_obsolete=True)
        MO_FILE.write_bytes(build_mo(catalog))

        missing = untranslated(catalog)
        total = sum(1 for message in catalog if message.id)
        self.stdout.write(f'{total} sentences, {len(missing)} without Portuguese yet.')
        for sentence in missing:
            self.stdout.write(f'  - {sentence}')
