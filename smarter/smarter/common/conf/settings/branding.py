# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Replace the name, contact details, links and logo of Smarter with those of the organization that operates the platform.

Anyone can host Smarter for their own users, who should see the operator's identity and not that of The Smarter Project.
The templates and the web console therefore contain no names or addresses. They read these settings, which appear in:

- the web console, through its session api, and the templates, through
  :func:`~smarter.apps.core.platform.context_processors.branding`
- emails, e.g. the welcome email and its signature
- the previews that search engines and social networks show of the platform's pages
- the Account of the platform's administrator, which ``manage.py create_smarter_admin`` creates from the address, time
  zone and currency

The defaults are either those of The Smarter Project or placeholders such as ``123 Main St``. An operator should set at
least the following values:

.. code-block:: console

    SMARTER_PLATFORM_BRANDING_PRODUCT_NAME=Acme AI Platform
    SMARTER_PLATFORM_BRANDING_CORPORATE_NAME=Acme Corporation
    SMARTER_PLATFORM_BRANDING_SUPPORT_EMAIL=support@example.com
    SMARTER_PLATFORM_BRANDING_PRIMARY_CONTACT=Jane Smith
"""

import zoneinfo
from typing import Optional
from urllib.parse import urljoin

from pydantic import AnyUrl, BaseModel, EmailStr, Field, HttpUrl, model_validator

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import (
    before_field_validator,
    field_default,
    has_field,
    input_value,
    with_derived_default,
)
from smarter.common.exceptions import SmarterConfigurationError
from smarter.lib.django.validators import SmarterValidator


class BrandingSettings(BaseModel):
    """
    Declare the identity of the organization that operates the platform.

    Every field has a default, and most of them are plain text for display. An empty value is replaced with the default,
    because Kubernetes and docker-compose pass an unset variable as an empty string. The exception is
    :attr:`platform_branding_address2`, which can be empty.

    .. code-block:: python

        from smarter.common.conf import smarter_settings

        subject = f"Welcome to {smarter_settings.platform_branding_product_name}"
    """

    platform_branding_app_name: str = Field(
        "Smarter",
        description="The application's name, which prefixes the names of the platform's Django apps in the admin and the web console.",
        examples=["Acme AI"],
        title="Branding App Name",
    )
    """
    The name that precedes the names of the Django apps in the Django admin and the web console.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_APP_NAME``

    :type: str
    :default: ``"Smarter"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_app_name")
    def validate_platform_branding_app_name(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_app_name` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_app_name")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"platform_branding_app_name of type {type(v)} is not a str.")
        return v

    platform_branding_product_name: str = Field(
        "The Smarter Project",
        description="The product's name, shown in the web console, emails and documentation.",
        examples=["Acme AI Platform"],
        title="Branding Product Name",
    )
    """
    The name of the product, as users see it in the web console, in emails and on the pages of deployed LLMClients.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_PRODUCT_NAME``

    :type: str
    :default: ``"The Smarter Project"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_product_name")
    def validate_platform_branding_product_name(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_product_name` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_product_name")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"platform_branding_product_name of type {type(v)} is not a str.")
        return v

    platform_branding_product_description: str = Field(
        "An open source, no-code AI authoring platform designed for instructional use.",
        description="A one-sentence description of the product, shown in the web console and in page metadata.",
        examples=["A no-code AI platform for Acme's teams."],
        title="Branding Product Description",
    )
    """
    A description of the product in one sentence.

    Search engines and social networks show it in the previews of the platform's pages, because the templates use it as
    page metadata.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_PRODUCT_DESCRIPTION``

    :type: str
    :default: ``"An open source, no-code AI authoring platform designed for instructional use."``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_product_description")
    def validate_platform_branding_product_description(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_product_description` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_product_description")
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"platform_branding_product_description of type {type(v)} is not a str.")
        return v

    platform_branding_cdn_url: HttpUrl = Field(
        HttpUrl("https://cdn.smarter.sh"),
        description="The CDN of the product's own static assets, e.g. its logo and Open Graph image.",
        examples=["https://cdn.example.com"],
        title="Branding CDN URL",
    )
    """
    The content delivery network that serves the logo and the Open Graph image.

    The Open Graph image is the picture that social networks display with a link to the platform. It must be located at
    ``/cms/img/smarter_og_image.png``, and the logo at ``/images/logo/smarter-crop.png``. This CDN is separate from that
    of the platform's own static files.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_CDN_URL``

    :type: HttpUrl
    :default: ``"https://cdn.smarter.sh"``
    """

    @before_field_validator("platform_branding_cdn_url")
    def validate_platform_branding_cdn_url(cls, v: Optional[HttpUrl]) -> HttpUrl:
        """
        Replace an empty :attr:`platform_branding_cdn_url` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_cdn_url")
        return v

    platform_branding_docs_url: HttpUrl = Field(
        HttpUrl("https://docs.smarter.sh"),
        description="The product's documentation site, linked from the web console and the api.",
        examples=["https://docs.example.com"],
        title="Branding Documentation URL",
    )
    """
    The documentation site, to which the web console, Smarter Chat and the App Builder link.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_DOCS_URL``

    :type: HttpUrl
    :default: ``"https://docs.smarter.sh"``
    """

    @before_field_validator("platform_branding_docs_url")
    def validate_platform_branding_docs_url(cls, v: Optional[HttpUrl]) -> HttpUrl:
        """
        Replace an empty :attr:`platform_branding_docs_url` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_docs_url")
        return v

    platform_branding_blog_url: HttpUrl = Field(
        HttpUrl("https://blog.smarter.sh"),
        description="The product's blog, e.g. its release announcements.",
        examples=["https://blog.example.com"],
        title="Branding Blog URL",
    )
    """
    The blog, from which the dashboard of the web console shows the latest posts.

    It must be a WordPress site, because the dashboard reads it through the WordPress REST api.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_BLOG_URL``

    :type: HttpUrl
    :default: ``"https://blog.smarter.sh"``
    """

    @before_field_validator("platform_branding_blog_url")
    def validate_platform_branding_blog_url(cls, v: Optional[HttpUrl]) -> HttpUrl:
        """
        Replace an empty :attr:`platform_branding_blog_url` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_blog_url")
        return v

    platform_branding_corporate_name: str = Field(
        "Lawrence P. McDaniel",
        description="The corporate name used for branding purposes throughout the platform.",
        examples=["Acme Corporation"],
        title="Branding Corporate Name",
    )
    """
    The name of the organization that operates the platform.

    It appears in the copyright notice, and is the company name of the platform administrator's Account.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_CORPORATE_NAME``

    :type: str
    :default: ``"Lawrence P. McDaniel"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_corporate_name")
    def validate_platform_branding_corporate_name(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_corporate_name` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_corporate_name")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_corporate_name of type {type(v)} is not a str.")

        return v

    platform_branding_support_phone_number: str = Field(
        "(###) 555-1212",
        description="The support phone number used for branding purposes throughout the platform.",
        examples=["+1-800-555-1234"],
        title="Branding Support Phone Number",
    )
    """
    The telephone number at which users can reach support.

    The default is a placeholder. The number also becomes the telephone number of the platform administrator's Account.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_SUPPORT_PHONE_NUMBER``

    :type: str
    :default: ``"(###) 555-1212"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_support_phone_number")
    def validate_platform_branding_support_phone_number(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_support_phone_number` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_support_phone_number")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_support_phone_number of type {type(v)} is not a str.")

        return v

    platform_branding_support_email: EmailStr = Field(
        "lpm0073@gmail.com",
        description="The support email address used for branding purposes throughout the platform.",
        title="Branding Support Email",
    )
    """
    The email address at which users can reach support.

    The platform shows it in emails, and in the responses to clients that it has blocked, so that a user who is blocked
    by mistake knows whom to contact. An operator should always set it, because the default belongs to the author of
    Smarter.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_SUPPORT_EMAIL``

    :type: EmailStr
    :default: ``"lpm0073@gmail.com"``
    :raises SmarterConfigurationError: If the value isn't a string.
    """

    @before_field_validator("platform_branding_support_email")
    def validate_platform_branding_support_email(cls, v: Optional[EmailStr]) -> EmailStr:
        """
        Verify the format of :attr:`platform_branding_support_email`, or return the default if it is empty.

        :param v: The value.
        :returns: The email address, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        :raises SmarterValueError: If the value isn't a valid email address.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_support_email")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_support_email of type {type(v)} is not a EmailStr.")
        SmarterValidator.validate_email(v)

        return v

    platform_branding_address1: str = Field(
        "123 Main St, Anytown, USA",
        description="The corporate address used for branding purposes throughout the platform.",
        examples=["123 Main St, Anytown, USA"],
        title="Branding Address",
    )
    """
    The first line of the postal address of the organization.

    The address is available to the web console and to templates, and is also that of the platform administrator's
    Account. The defaults are placeholders.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_ADDRESS1``

    :type: str
    :default: ``"123 Main St, Anytown, USA"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_address1")
    def validate_branding_address(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_address1` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_address1")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_address1 of type {type(v)} is not a str.")

        return v

    platform_branding_address2: Optional[str] = Field(
        "Suite 100",
        description="The second line of the corporate address used for branding purposes throughout the platform.",
        examples=["Suite 100"],
        title="Branding Address Line 2",
    )
    """
    The second line of the postal address, or None if there isn't one.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_ADDRESS2``

    :type: Optional[str]
    :default: ``"Suite 100"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_address2")
    def validate_platform_branding_address2(cls, v: Optional[str]) -> Optional[str]:
        """
        Convert an empty :attr:`platform_branding_address2` to None, so that it is omitted from the address.

        :param v: The value.
        :returns: The value, or None if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return None

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_address2 of type {type(v)} is not a str.")

        return v

    platform_branding_city: str = Field(
        "Anytown",
        description="The corporate city used for branding purposes throughout the platform.",
        examples=["Anytown"],
        title="Branding City",
    )
    """
    The city of the postal address.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_CITY``

    :type: str
    :default: ``"Anytown"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_city")
    def validate_platform_branding_city(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_city` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_city")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_city of type {type(v)} is not a str.")

        return v

    platform_branding_state: str = Field(
        "CA",
        description="The corporate state used for branding purposes throughout the platform.",
        examples=["CA"],
        title="Branding State",
    )
    """
    The state or province of the postal address.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_STATE``

    :type: str
    :default: ``"CA"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_state")
    def validate_platform_branding_state(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_state` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_state")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_state of type {type(v)} is not a str.")

        return v

    platform_branding_postal_code: str = Field(
        "12345",
        description="The corporate postal code used for branding purposes throughout the platform.",
        examples=["12345"],
        title="Branding Postal Code",
    )
    """
    The postal code of the postal address.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_POSTAL_CODE``

    :type: str
    :default: ``"12345"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_postal_code")
    def validate_platform_branding_postal_code(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_postal_code` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_postal_code")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_postal_code of type {type(v)} is not a str.")

        return v

    platform_branding_country: str = Field(
        "USA",
        description="The corporate country used for branding purposes throughout the platform.",
        examples=["USA"],
        title="Branding Country",
    )
    """
    The country of the postal address.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_COUNTRY``

    :type: str
    :default: ``"USA"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_country")
    def validate_platform_branding_country(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_country` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_country")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_country of type {type(v)} is not a str.")

        return v

    platform_branding_currency: str = Field(
        "USD",
        description="The currency used for branding purposes throughout the platform.",
        examples=["USD"],
        title="Branding Currency",
    )
    """
    The currency of the platform administrator's Account, as an ISO 4217 code.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_CURRENCY``

    :type: str
    :default: ``"USD"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_currency")
    def validate_platform_branding_currency(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_currency` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_currency")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_currency of type {type(v)} is not a str.")

        return v

    platform_branding_timezone: str = Field(
        "America/Denver",
        description="The timezone used for branding purposes throughout the platform.",
        examples=["America/New_York"],
        title="Branding Timezone",
    )
    """
    The time zone of the platform administrator's Account, as an IANA name, e.g. ``America/Los_Angeles``.

    It is also the time zone of the platform administrator's Account.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_TIMEZONE``

    :type: str
    :default: ``"America/Denver"``
    :raises SmarterConfigurationError: If the value is not a string, or isn't an IANA time zone.
    """

    @before_field_validator("platform_branding_timezone")
    def validate_platform_branding_timezone(cls, v: Optional[str]) -> str:
        """
        Verify that :attr:`platform_branding_timezone` is an IANA time zone, or return the default if it is empty.

        :param v: The value.
        :returns: The time zone, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string, or isn't an IANA time zone.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_timezone")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_timezone of type {type(v)} is not a str.")

        try:
            zoneinfo.ZoneInfo(v)
        except (zoneinfo.ZoneInfoNotFoundError, ValueError) as e:
            raise SmarterConfigurationError(
                f"branding_timezone {v!r} is not an IANA timezone, e.g. America/Los_Angeles."
            ) from e

        return v

    platform_branding_contact_url: Optional[HttpUrl] = Field(
        HttpUrl("https://lawrencemcdaniel.com/"),
        description="The contact URL used for branding purposes throughout the platform.",
        examples=["https://www.example.com/contact"],
        title="Branding Contact URL",
    )
    """
    The contact page, to which emails and the App Builder link.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_CONTACT_URL``

    :type: Optional[HttpUrl]
    :default: ``"https://lawrencemcdaniel.com/"``
    """

    @before_field_validator("platform_branding_contact_url")
    def validate_platform_branding_contact_url(cls, v: Optional[HttpUrl]) -> Optional[HttpUrl]:
        """
        Replace an empty :attr:`platform_branding_contact_url` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v == "":
            return field_default(cls, "platform_branding_contact_url")
        return v

    platform_branding_primary_contact: str = Field(
        "Lawrence McDaniel",
        description="The name of the person who is the technical point of contact for this platform.",
        examples=["Lawrence McDaniel"],
        title="Branding Primary Contact",
    )
    """
    The name of the person who signs the welcome email and the invitation to Slack.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_PRIMARY_CONTACT``

    :type: str
    :default: ``"Lawrence McDaniel"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_primary_contact")
    def validate_platform_branding_primary_contact(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_primary_contact` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_primary_contact")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_primary_contact of type {type(v)} is not a str.")

        return v

    platform_branding_support_hours: str = Field(
        "MON-FRI 9:00 AM - 5:00 PM GMT-6 (CST)",
        description="The support hours used for branding purposes throughout the platform.",
        examples=["Mon-Fri 9am-5pm EST"],
        title="Branding Support Hours",
    )
    """
    The hours in which support is available, as text to display, including the time zone.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_SUPPORT_HOURS``

    :type: str
    :default: ``"MON-FRI 9:00 AM - 5:00 PM GMT-6 (CST)"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("platform_branding_support_hours")
    def validate_platform_branding_support_hours(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`platform_branding_support_hours` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_branding_support_hours")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"branding_support_hours of type {type(v)} is not a str.")

        return v

    platform_branding_url_facebook: Optional[HttpUrl] = Field(
        HttpUrl("https://facebook.com"),
        description="The Facebook URL used for branding purposes throughout the platform.",
        examples=["https://www.facebook.com/example"],
        title="Branding URL Facebook",
    )
    """
    The Facebook page of the organization.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_URL_FACEBOOK``

    :type: Optional[HttpUrl]
    :default: ``"https://facebook.com"``
    """

    @before_field_validator("platform_branding_url_facebook")
    def validate_platform_branding_url_facebook(cls, v: Optional[HttpUrl]) -> Optional[HttpUrl]:
        """
        Replace an empty :attr:`platform_branding_url_facebook` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v == "":
            return field_default(cls, "platform_branding_url_facebook")
        return v

    platform_branding_url_twitter: Optional[HttpUrl] = Field(
        HttpUrl("https://x.com/fullstackwlarry"),
        description="The Twitter URL used for branding purposes throughout the platform.",
        examples=["https://www.twitter.com/example"],
        title="Branding URL Twitter",
    )
    """
    The X (formerly Twitter) profile of the organization, to which emails link.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_URL_TWITTER``

    :type: Optional[HttpUrl]
    :default: ``"https://x.com/fullstackwlarry"``
    """

    @before_field_validator("platform_branding_url_twitter")
    def validate_platform_branding_url_twitter(cls, v: Optional[HttpUrl]) -> Optional[HttpUrl]:
        """
        Replace an empty :attr:`platform_branding_url_twitter` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v == "":
            return field_default(cls, "platform_branding_url_twitter")
        return v

    platform_branding_url_linkedin: Optional[HttpUrl] = Field(
        HttpUrl("https://www.linkedin.com/in/lawrencemcdaniel/"),
        description="The LinkedIn URL used for branding purposes throughout the platform.",
        examples=["https://www.linkedin.com/company/example"],
        title="Branding URL LinkedIn",
    )
    """
    The LinkedIn profile of the organization, to which emails link.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_URL_LINKEDIN``

    :type: Optional[HttpUrl]
    :default: ``"https://www.linkedin.com/in/lawrencemcdaniel/"``
    """

    @before_field_validator("platform_branding_url_linkedin")
    def validate_platform_branding_url_linkedin(cls, v: Optional[HttpUrl]) -> Optional[HttpUrl]:
        """
        Replace an empty :attr:`platform_branding_url_linkedin` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v == "":
            return field_default(cls, "platform_branding_url_linkedin")
        return v

    platform_branding_url_slack: Optional[HttpUrl] = Field(
        HttpUrl("https://join.slack.com/t/thesmarterproject/shared_invite/zt-4f0t6v46q-e2c5Of4hS4fBr_XwfQARCw"),
        description="The invite link of the Slack workspace that the platform's emails invite users to.",
        examples=["https://join.slack.com/t/example/shared_invite/zt-example"],
        title="Branding URL Slack",
    )
    """
    The invitation link of the community's Slack workspace.

    The welcome email contains it, as does the invitation that is sent two days later.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_URL_SLACK``

    :type: Optional[HttpUrl]
    :default: The invitation link of The Smarter Project's workspace
    """

    @before_field_validator("platform_branding_url_slack")
    def validate_platform_branding_url_slack(cls, v: Optional[HttpUrl]) -> Optional[HttpUrl]:
        """
        Replace an empty :attr:`platform_branding_url_slack` with the default.

        :param v: The value.
        :returns: The value, or the default if it is empty.
        """
        if v is None or v == "":
            return field_default(cls, "platform_branding_url_slack")
        return v

    platform_branding_logo: Optional[AnyUrl] = Field(
        None,
        description="The URL to the platform's logo image.",
        examples=["https://cdn.example.com/logo.png"],
        title="Platform Logo URL",
    )
    """
    The url of the logo.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_LOGO``

    :type: Optional[AnyUrl]
    :default: ``/images/logo/smarter-crop.png`` on :attr:`platform_branding_cdn_url`. See
        :meth:`derive_branding_defaults`.
    """

    @before_field_validator("platform_branding_logo")
    def validate_platform_branding_logo(cls, v: Optional[AnyUrl]) -> AnyUrl:
        """
        Verify that :attr:`platform_branding_logo` isn't None.

        :param v: The value.
        :returns: The url.
        :raises SmarterConfigurationError: If the value is None.
        """
        if v is None:
            raise SmarterConfigurationError("platform_branding_logo is not set.")
        return v

    platform_branding_marketing_site_url: Optional[HttpUrl] = Field(
        None,
        description="The URL to the platform's marketing site.",
        examples=["https://www.example.com"],
        title="Marketing Site URL",
    )
    """
    The public website of the organization, as opposed to the web console.

    The links to legal information, plans and support in the web console's footer lead to it.

    Environment variable: ``SMARTER_PLATFORM_BRANDING_MARKETING_SITE_URL``

    :type: Optional[HttpUrl]
    :default: ``https://`` and the root domain, e.g. ``https://example.com``. See :meth:`derive_branding_defaults`.
    """

    @before_field_validator("platform_branding_marketing_site_url")
    def validate_platform_branding_marketing_site_url(cls, v: Optional[HttpUrl]) -> HttpUrl:
        """
        Return :attr:`platform_branding_marketing_site_url` unchanged.

        :param v: The value.
        :returns: The url.
        """
        return v  # type: ignore

    @model_validator(mode="before")
    @classmethod
    def derive_branding_defaults(cls, data: object) -> object:
        """
        Derive the logo from the CDN's url, and the marketing site from the root domain, unless they are set.

        :param data: The input data.
        :returns: The data, including the derived defaults.
        """
        cdn_url = input_value(cls, data, "platform_branding_cdn_url")
        logo = urljoin(str(cdn_url), "/images/logo/smarter-crop.png")
        data = with_derived_default(data, "platform_branding_logo", logo)
        if not has_field(cls, "platform_root_domain"):
            return data
        root_domain = input_value(cls, data, "platform_root_domain")
        marketing_site_url = f"https://{root_domain}"
        return with_derived_default(data, "platform_branding_marketing_site_url", marketing_site_url)


__all__ = ["BrandingSettings"]
