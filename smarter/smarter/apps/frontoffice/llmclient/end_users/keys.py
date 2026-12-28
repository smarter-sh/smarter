"""The hash that identifies a user in the database and in cache keys, in place of the user's id."""

from django.utils.crypto import salted_hmac

from .const import HASH_SALT


def end_user_key(llmclient_id: int, user_id: str) -> str:
    """
    Return the hash that identifies a user of an LLMClient.

    The hash is keyed with the platform's secret key, so it cannot be found by hashing likely ids, such as email
    addresses. It includes the LLMClient's id, so that the same person has unrelated hashes in two LLMClients.

    :param llmclient_id: The LLMClient's id.
    :param user_id: The user's id in the application that embeds the chat.
    :returns: The SHA-256 HMAC, as 64 hexadecimal digits.
    """
    value = f"{llmclient_id}:{user_id}"
    digest = salted_hmac(HASH_SALT, value, algorithm="sha256")
    return digest.hexdigest()


__all__ = ["end_user_key"]
