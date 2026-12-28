"""
Provides :class:`ApiPluginRequest`, the HTTP request of one tool call.

The manifest gives the request's static values, and :func:`merge_arguments` adds the LLM's arguments to them.
"""

from dataclasses import dataclass
from typing import Any, Optional, Union

from smarter.apps.backoffice.llmtool.end_user import mentions_user_id
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

from .common import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)


@dataclass(frozen=True)
class ApiPluginRequest:
    """
    An ApiPlugin's request: its manifest, with the LLM's arguments in their places.

    See :meth:`ApiPlugin.resolved_request`.
    """

    method: str
    endpoint: str
    url_params: SmarterDictType
    headers: dict[str, str]
    body: Optional[Union[SmarterDictType, list[Any]]]


def merge_arguments(static: SmarterDictType, arguments: SmarterDictType) -> SmarterDictType:
    """
    Add the LLM's arguments to the static values of a manifest's ``urlParams`` or ``body``.

    :param static: The static values. The arguments replace those of the same name, except one that contains
        ``{smarter_user_id}``, so that nobody can talk the LLM into asking for another user's data.
    :param arguments: The LLM's arguments.
    :returns: A new dict.
    """
    merged = dict(static)
    for name, value in arguments.items():
        if mentions_user_id(static.get(name)):
            logger.warning("the LLM's argument %s was dropped: its value is the signed-in user's id", name)
            continue
        merged[name] = value
    return merged
