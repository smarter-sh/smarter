"""The languages of the web console."""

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
