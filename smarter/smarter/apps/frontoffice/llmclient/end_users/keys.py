"""The hash that stands for an LLMClient's user in the database and in cache keys."""

from django.utils.crypto import salted_hmac

from .const import HASH_SALT


def end_user_key(llmclient_id: int, user_id: str) -> str:
    """
    Return the hash that stands for an LLMClient's user in the database.

    It is keyed with the platform's secret key, so that it can't be computed from a list of likely ids, e.g. email
    addresses, and includes the LLMClient, so that a user of two LLMClients can't be recognized as one person.

    :param llmclient_id: The LLMClient's id.
    :param user_id: The user's id in the application that embeds the chat.
    :returns: 64 hexadecimal digits.
    """
    value = f"{llmclient_id}:{user_id}"
    digest = salted_hmac(HASH_SALT, value, algorithm="sha256")
    return digest.hexdigest()


__all__ = ["end_user_key"]
