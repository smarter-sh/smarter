"""
The validators and the defaults of an account's codes: its country, language, time zone and currency.

An account can be created or edited from an Account manifest, with the ``create_account`` command, or in the web
console. All of these accept the same codes and start from the same defaults, because they share this module.

**What it provides**

- :func:`validate_country`, :func:`validate_language`, :func:`validate_timezone` and :func:`validate_currency`: each
  returns the code that it was given, or raises ``SmarterValueError``. A Pydantic validator can therefore call them
  directly.
- ``ACCOUNT_CODE_VALIDATORS``: the same four functions, by the name of the
  :class:`~smarter.apps.core.account.models.Account` field that each one validates.
- ``ACCOUNT_DEFAULT_COUNTRY`` and the other defaults, for an account that specifies no value.

**Who uses it**

- The Account manifest's ``spec.config``
  (:class:`~smarter.apps.core.identity.manifest.models.account.spec.SAMAccountSpecConfig`).
- :func:`~smarter.apps.core.account.membership.new_accounts.check_account_details`, which the ``create_account`` command
  and the web console's account pages call.

.. code-block:: python

    validate_language("en-US")  # returns "en-US"
    validate_language("en-XX")  # raises SmarterValueError: XX is not an ISO 3166 country
"""

import zoneinfo
from typing import Callable

import pycountry

from smarter.common.exceptions import SmarterValueError

ACCOUNT_DEFAULT_COUNTRY = "US"
"""The ISO 3166 code of the country of an account that doesn't name one."""

ACCOUNT_DEFAULT_LANGUAGE = "en-US"
"""The BCP 47 tag of the language of an account that doesn't name one."""

ACCOUNT_DEFAULT_TIMEZONE = "America/New_York"
"""The IANA name of the time zone of an account that doesn't name one."""

ACCOUNT_DEFAULT_CURRENCY = "USD"
"""The ISO 4217 code of the currency of an account that doesn't name one."""


def validate_currency(value: str) -> str:
    """
    Check that the currency is an ISO 4217 code, e.g. ``USD``.

    :param value: The currency code.
    :returns: The currency code.
    :raises SmarterValueError: when it is not an ISO 4217 code.
    """
    currency = pycountry.currencies.get(alpha_3=value)
    if not currency:
        raise SmarterValueError("Invalid ISO 4217 currency code. Use 3-letter code. Example: 'USD'")
    return value


def validate_country(value: str) -> str:
    """
    Check that the country is an ISO 3166 two- or three-letter code, e.g. ``US`` or ``USA``.

    :param value: The country code.
    :returns: The country code.
    :raises SmarterValueError: when it is not an ISO 3166 code.
    """
    two_letter_country = pycountry.countries.get(alpha_2=value)
    three_letter_country = pycountry.countries.get(alpha_3=value)
    if not two_letter_country and not three_letter_country:
        raise SmarterValueError("Invalid ISO 3166 country code. Use 2-letter or 3-letter code. Example: 'US' or 'USA'")
    return value


def validate_language(value: str) -> str:
    """
    Check that the language is a BCP 47 tag, e.g. ``en`` or ``en-US``.

    The language must be an ISO 639 code, and the region, if any, an ISO 3166 two-letter code.

    :param value: The language tag.
    :returns: The language tag.
    :raises SmarterValueError: when the language or the region is not valid.
    """
    # a BCP 47 tag is the language, then optionally a hyphen and the region: "en", or "en" and "US" for "en-US".
    parts = value.split("-")
    language_code = parts[0]
    language = pycountry.languages.get(alpha_2=language_code)
    if not language:
        language = pycountry.languages.get(alpha_3=language_code)
    if not language:
        raise SmarterValueError("Invalid language code")
    if len(parts) > 1:
        region_code = parts[1]
        region = pycountry.countries.get(alpha_2=region_code)
        if not region:
            raise SmarterValueError("Invalid BCP 47 language tag. Example: 'en' or 'en-US'")
    return value


def validate_timezone(value: str) -> str:
    """
    Check that the time zone is an IANA time zone, e.g. ``America/New_York``.

    :param value: The time zone.
    :returns: The time zone.
    :raises SmarterValueError: when :class:`zoneinfo.ZoneInfo` can't load it.
    """
    try:
        zoneinfo.ZoneInfo(value)
    except Exception as e:
        raise SmarterValueError("Invalid IANA timezone. Example: 'America/New_York'") from e
    return value


ACCOUNT_CODE_VALIDATORS: dict[str, Callable[[str], str]] = {
    "country": validate_country,
    "language": validate_language,
    "timezone": validate_timezone,
    "currency": validate_currency,
}
"""The validator of each coded field of an Account, keyed by the field's name."""


__all__ = [
    "ACCOUNT_CODE_VALIDATORS",
    "ACCOUNT_DEFAULT_COUNTRY",
    "ACCOUNT_DEFAULT_CURRENCY",
    "ACCOUNT_DEFAULT_LANGUAGE",
    "ACCOUNT_DEFAULT_TIMEZONE",
    "validate_country",
    "validate_currency",
    "validate_language",
    "validate_timezone",
]
