"""
Writes the LLM's arguments into a SqlPlugin's query, as escaped SQL literals.

An argument can't end its literal and add SQL of its own: :func:`sql_value` escapes it, and :func:`interpolate` puts the
result in the place of its placeholder.
"""

import re
from typing import Any, Optional

from smarter.apps.backoffice.llmtool.end_user import (
    USER_ID_PARAMETER,
    USER_ID_PLACEHOLDER,
)
from smarter.lib import json
from smarter.lib.typing import SmarterDictType


def sql_value(val: Any, backslash_escapes: bool) -> str:
    """
    Return a value as a SQL literal.

    :param val: The value.
    :param backslash_escapes: Whether the database treats a backslash in a string as an escape character.
    :returns: e.g. ``NULL``, ``TRUE``, ``42`` or ``'O''Brien'``.
    """
    if val is None:
        return "NULL"
    if isinstance(val, bool):
        return "TRUE" if val else "FALSE"
    if isinstance(val, (int, float)):
        return str(val)
    # everything else is quoted as a string literal. json encode lists and dicts
    # rather than interpolating their raw python repr into the query.
    if not isinstance(val, str):
        val = json.dumps(val)
    if backslash_escapes:
        # MySQL and MariaDB treat backslash as an escape character inside string
        # literals, which would otherwise allow a value to escape its closing quote.
        val = val.replace("\\", "\\\\")
    # Escape single quotes for SQL
    return "'" + val.replace("'", "''") + "'"


def interpolate(sql: str, params: SmarterDictType, user_id: Optional[str], backslash_escapes: bool) -> str:
    """
    Replace the placeholders of a SQL query, e.g. ``{max_cost}``, with values.

    :param sql: The query, from the plugin's manifest.
    :param params: The LLM's arguments. One that is missing is ``NULL``.
    :param user_id: The id of the chat's signed-in user, for ``{smarter_user_id}``, whatever the LLM passed for it. None
        leaves that placeholder as it is, for a query that is logged or is part of a cache key.
    :param backslash_escapes: See :func:`sql_value`.
    :returns: The query.
    """

    def replacement(match: re.Match[str]) -> str:
        """
        Return the value of one placeholder, as a SQL literal.

        :param match: The match of a placeholder, whose first group is its name.
        :returns: The literal. The user's id is a placeholder of its own if there is no user.
        """
        name = match.group(1)
        if name != USER_ID_PARAMETER:
            return sql_value(params.get(name), backslash_escapes)
        if user_id is None:
            return USER_ID_PLACEHOLDER
        return sql_value(user_id, backslash_escapes)

    # \{(\w+)\} means "a name of letters, digits and underscores, in braces". group(1) is the name.
    return re.sub(r"\{(\w+)\}", replacement, sql)
