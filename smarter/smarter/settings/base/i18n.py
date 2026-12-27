"""
Internationalization settings: the languages of the web console, the message catalogs and the time zone.

The console is available in every language in :data:`LANGUAGES`. For each request,
:class:`smarter.apps.core.account.middleware.console.SmarterLocaleMiddleware` selects the language from the language
cookie, the user's profile or the browser's ``Accept-Language`` header. Dates are stored in UTC.

See :doc:`/smarter-framework/developer-reference/translations` and https://docs.djangoproject.com/en/6.0/topics/i18n/.
"""

from .core import BASE_DIR

LANGUAGE_CODE = "en"
"""
The default language, English, in which all messages are written in the source code.

It applies if neither the user nor the browser requests another language in :data:`LANGUAGES`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#language-code
"""

TIME_ZONE = "UTC"
"""
The default time zone, UTC, in which dates are displayed and entered unless another one is activated.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#time-zone
"""

USE_I18N = True
"""
Enable Django's translation system, so that messages are translated to the language of the request.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#use-i18n
"""

LANGUAGES = [
    ("en", "English"),
    ("es", "Spanish"),
    ("fr", "French"),
    ("pt-br", "Brazilian Portuguese"),
]
"""
The languages in which the Smarter web console is available.

English is the source language of every message, and the default. To add a
language, append it here, then generate and translate its message catalogs
with ``make i18n-messages LANGUAGE=<code>``. The language menu of the web
console lists every language here. The names are not translated, so each
language is listed in its own name.

Spanish is translated in Latin American Spanish, under the generic ``es``
code rather than ``es-419``. Django's ``LANG_INFO`` has no ``es-419``, so the
language menu would describe it as ``es`` and post ``es`` back. A browser
that asks for any variant of Spanish (``es-MX``, ``es-AR``, ``es-419``,
``es-ES``) gets it, and Django's own messages come from its ``es`` catalog.

Portuguese is Brazilian Portuguese, under Django's regional ``pt-br`` code,
whose catalogs are in ``locale/pt_BR``. A browser that asks for ``pt-BR``, or
for any other variant of Portuguese (``pt``, ``pt-PT``), gets it.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#languages
"""

LANGUAGE_COOKIE_AGE = 60 * 60 * 24 * 365
"""
The age of the language cookie, in seconds: one year.

Django's default is None, a cookie that the browser deletes when it closes, so the web console would
forget the user's choice of language, and fall back to the browser's. A signed-in user's choice is also
kept in their profile; see :mod:`smarter.apps.core.account.session.language`.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#language-cookie-age
"""

LOCALE_PATHS = [
    BASE_DIR / "locale",
]
"""
Where the web console's gettext message catalogs live.

``smarter/smarter/locale/<language>/LC_MESSAGES/`` holds ``django.po`` (the
Django templates and Python code) and ``djangojs.po`` (the React apps, served
to the browser by :class:`django.views.i18n.JavaScriptCatalog`). The compiled
``.mo`` files are built from them by ``compilemessages`` and are not committed.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#locale-paths
"""

USE_TZ = True
"""
Use datetimes that include a time zone, and store them in UTC.

Create the current time with :func:`django.utils.timezone.now`. ``datetime.now()`` returns a value without a time zone,
which can't be compared with the others.

See: https://docs.djangoproject.com/en/6.0/ref/settings/#use-tz
"""
