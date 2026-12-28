"""
Provide the languages that a user can select in the web console.

``settings.LANGUAGES`` contains the English names of the languages. A language selector should show each language in
that language itself, so that users find theirs even if they don't understand the current one. :func:`console_languages`
returns these names.
"""

from django.conf import settings
from django.utils import translation


def console_languages() -> list[tuple[str, str]]:
    """
    Return the languages in ``settings.LANGUAGES``, each with its native name.

    .. code-block:: python

        console_languages()
        # [("en", "English"), ("es", "Español"), ("fr", "Français"), ("pt-br", "Português Brasileiro")]

    :returns: ``(code, name)`` pairs, in the order of ``settings.LANGUAGES``. The first letter of each name is
        capitalized.
    :rtype: list[tuple[str, str]]
    """
    languages = []
    for code, _ in settings.LANGUAGES:
        info = translation.get_language_info(code)
        local_name = info["name_local"]
        name = local_name[:1].upper() + local_name[1:]
        languages.append((info["code"], name))
    return languages
