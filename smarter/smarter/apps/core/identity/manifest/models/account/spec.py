"""Smarter API Manifest - Plugin.spec."""

import os
from typing import ClassVar, Optional

from pydantic import Field, field_validator

from smarter.apps.core.account import validators
from smarter.apps.core.manifest.models import AbstractSAMSpecBase
from smarter.common.exceptions import SmarterValueError
from smarter.lib.django.validators import SmarterValidator

from .const import MANIFEST_KIND

filename = os.path.splitext(os.path.basename(__file__))[0]
MODULE_IDENTIFIER = f"{MANIFEST_KIND}.{filename}"


class SAMAccountSpecConfig(AbstractSAMSpecBase):
    """Smarter API Account Manifest Account.spec.config."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER + ".configuration"

    companyName: str = Field(
        ...,
        description=(
            f"{class_identifier}.companyName[str]. The legal entity of your Smarter {MANIFEST_KIND} for invoicing and legal correspondence."
        ),
    )
    phoneNumber: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.phoneNumber[str]. The primary phone number for the {MANIFEST_KIND}."),
    )
    address1: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.address1[str]. The primary address for the {MANIFEST_KIND}."),
    )
    address2: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.address2[str]. Optional. The secondary address for the {MANIFEST_KIND}."),
    )
    city: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.city[str]. The city for the {MANIFEST_KIND}."),
    )
    state: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.state[str]. The state for the {MANIFEST_KIND}."),
    )
    postalCode: Optional[str] = Field(
        None,
        description=(f"{class_identifier}.postalCode[str]. The postal code for the {MANIFEST_KIND}."),
    )
    country: str = Field(
        validators.ACCOUNT_DEFAULT_COUNTRY,
        description=(
            f"{class_identifier}.country[str]. The ISO 3166 country code for the {MANIFEST_KIND}. Default: USA."
        ),
    )
    language: str = Field(
        validators.ACCOUNT_DEFAULT_LANGUAGE,
        description=(
            f"{class_identifier}.language[str]. The primary BCP 47 language tag for the {MANIFEST_KIND}. Default: en-US."
        ),
    )
    timezone: str = Field(
        validators.ACCOUNT_DEFAULT_TIMEZONE,
        description=(
            f"{class_identifier}.timezone[str]. The primary IANA timezone for the {MANIFEST_KIND}. Default: America/New_York."
        ),
    )
    currency: str = Field(
        validators.ACCOUNT_DEFAULT_CURRENCY,
        description=(
            f"{class_identifier}.currency[str]. The primary ISO 4217 currency for the {MANIFEST_KIND}. Default: USD."
        ),
    )

    @field_validator("currency")
    def validate_currency(cls, v):
        """
        Check that the currency is an ISO 4217 code: see :func:`smarter.apps.core.account.validators.validate_currency`.

        :param v: The currency code.
        :returns: The currency code.
        :raises SmarterValueError: when it is not an ISO 4217 code.
        """
        return validators.validate_currency(v)

    @field_validator("country")
    def validate_country(cls, v):
        """
        Check that the country is an ISO 3166 code: see :func:`smarter.apps.core.account.validators.validate_country`.

        :param v: The country code.
        :returns: The country code.
        :raises SmarterValueError: when it is not an ISO 3166 code.
        """
        return validators.validate_country(v)

    @field_validator("language")
    def validate_language(cls, v):
        """
        Check that the language is a BCP 47 tag: see :func:`smarter.apps.core.account.validators.validate_language`.

        :param v: The language tag.
        :returns: The language tag.
        :raises SmarterValueError: when the language or the region is not valid.
        """
        return validators.validate_language(v)

    @field_validator("timezone")
    def validate_timezone(cls, v):
        """
        Check that the timezone is an IANA timezone: see :func:`smarter.apps.core.account.validators.validate_timezone`.

        :param v: The timezone.
        :returns: The timezone.
        :raises SmarterValueError: when :class:`zoneinfo.ZoneInfo` does not know it.
        """
        return validators.validate_timezone(v)

    parent: Optional[str] = Field(
        None,
        description=(
            f"{class_identifier}.parent[str]. Optional. The account number of the {MANIFEST_KIND} above this one in "
            "its organization, e.g. a department's company. Omitted means directly under the Smarter account, the "
            "root of the account tree."
        ),
    )
    shareScope: Optional[str] = Field(
        None,
        description=(
            f"{class_identifier}.shareScope[str]. Optional. The account number of this {MANIFEST_KIND} or one of "
            "its ancestors, whose whole subtree may read this account's resources, e.g. an IT department that "
            "shares its Secrets and Connections with its company. Omitted means that the account shares nothing."
        ),
    )
    useSharedResources: bool = Field(
        True,
        description=(
            f"{class_identifier}.useSharedResources[bool]. Optional. Whether this {MANIFEST_KIND}, and every one under "
            "it, may use what accounts outside its own subtree share. The Smarter account's resources, e.g. its "
            "Providers, are always shared. Omitted means yes."
        ),
    )
    hasStudents: bool = Field(
        False,
        description=(
            f"{class_identifier}.hasStudents[bool]. Optional. Whether this {MANIFEST_KIND} is a course's, whose users "
            "are students. Each of them is emailed an API key when they are added, and has at most one active key. "
            "Omitted means no."
        ),
    )

    @field_validator("parent", "shareScope")
    def validate_account_reference(cls, v):
        """
        Check that ``parent`` and ``shareScope`` are account numbers, e.g. ``1234-5678-9012``.

        :param v: The account number, or None.
        :returns: The account number, or None.
        :raises SmarterValueError: when it is not an account number.
        """
        if v is None:
            return v
        if not SmarterValidator.is_valid_account_number(v):
            raise SmarterValueError("Invalid account number. Example: '1234-5678-9012'")
        return v


class SAMAccountSpec(AbstractSAMSpecBase):
    """Smarter API Account Manifest Account.spec."""

    class_identifier: ClassVar[str] = MODULE_IDENTIFIER

    config: SAMAccountSpecConfig = Field(
        ...,
        description=(f"{class_identifier}.config[object]. The configuration for the {MANIFEST_KIND}."),
    )
