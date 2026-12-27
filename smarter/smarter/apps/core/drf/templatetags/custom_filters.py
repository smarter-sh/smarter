"""
Template filters of the API Keys app, for showing text that was escaped on its way to the template.

Text that passed through Python's ``bytes`` or ``repr()`` can arrive in a template with an escape sequence in place of
an accented letter, or wrapped in ``b'...'``, which means nothing to a reader. The filter :func:`unescape_unicode` turns
it back into readable text.

A template uses it as follows::

    {% load custom_filters %}
    {{ message|unescape_unicode }}

The filter removes every single quote and backslash, including those that belong to the text, such as the apostrophe in
"don't". Use it only for text without them.
"""

import codecs

from django import template

register = template.Library()


@register.filter
def unescape_unicode(value):
    """
    Decode backslash escapes such as ``\\u00e9``, then remove ``b'``, single quotes and backslashes.

    :param value: The escaped string.
    :returns: The unescaped string.
    """
    decoded = str(codecs.decode(value, "unicode_escape"))
    without_bytes_prefix = decoded.replace("b'", "")
    without_quotes = without_bytes_prefix.replace("'", "")
    unescaped = without_quotes.replace("\\", "")
    return unescaped
