"""
Length limits for the system roles in manifests, such as ``defaultSystemRole`` of an LLMClient.

A system role that exceeds the maximum length is rejected, because it is probably a mistake, e.g. a pasted document. An
unusually long one is accepted with a warning. The limits are independent of the context window of the model.
"""

from smarter.lib import logging

logger = logging.getSmarterLogger(__name__)

SMARTER_MAX_SYSTEM_ROLE_LENGTH = 32768
"""The maximum number of characters in a system role, equivalent to about 8,000 tokens."""

SMARTER_LONG_SYSTEM_ROLE_LENGTH = 8192
"""The number of characters in a system role above which a warning is logged, equivalent to about 2,000 tokens."""


def warn_if_long_system_role(value: str, field: str) -> str:
    """
    Log a warning if a system role is longer than :data:`SMARTER_LONG_SYSTEM_ROLE_LENGTH`.

    The system role is sent with every prompt, so its length increases the cost of each one.

    :param value: The system role.
    :param field: The name of the manifest field, e.g. ``LLMClient.spec.config.defaultSystemRole``.
    :returns: The system role, unchanged.
    """
    if len(value) > SMARTER_LONG_SYSTEM_ROLE_LENGTH:
        logger.warning(
            "%s is %s characters long, more than %s. It is sent with every prompt.",
            field,
            len(value),
            SMARTER_LONG_SYSTEM_ROLE_LENGTH,
        )
    return value


__all__ = ["SMARTER_LONG_SYSTEM_ROLE_LENGTH", "SMARTER_MAX_SYSTEM_ROLE_LENGTH", "warn_if_long_system_role"]
