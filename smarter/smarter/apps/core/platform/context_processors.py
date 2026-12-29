"""
Gives every Django template the platform's own name, logo and contact details.

An organization can run Smarter under its own brand. Its users then expect that company's name, support address and logo
in the emails they receive and on the pages they visit, not Smarter's. The operator sets these values once, in the
``SMARTER_PLATFORM_BRANDING_*`` environment variables, and a template uses them without knowing where they come from.

Most of what people see is the web console, a React application that gets its branding from its session. The templates
are those that Django still renders, such as the error pages, the welcome email and the password reset email.

:func:`branding` is a Django context processor: Django calls it whenever it renders a template with a request, because
it is listed in the ``context_processors`` of the ``TEMPLATES`` setting.
"""

from datetime import datetime
from typing import TYPE_CHECKING
from urllib.parse import urljoin

from cache_results import cache_results

from smarter.common.conf import smarter_settings
from smarter.common.utils import snake_case
from smarter.lib import logging
from smarter.lib.typing import SmarterDictType

if TYPE_CHECKING:
    from django.http import HttpRequest

logger = logging.getSmarterLogger(__name__)


def branding(request: "HttpRequest") -> SmarterDictType:  # pylint: disable=unused-argument
    """
    Return the platform's brand, as the ``branding`` variable of a Django template.

    The welcome email uses it as well: :mod:`smarter.apps.core.account.models.account` calls it directly, because an
    email has no request of its own.

    The variable has these values, among others:

    - the names of the platform and the product, and the organization that operates it, with its address
    - the logo, the website, the documentation and the profiles on social media
    - how to reach support: ``support_email``, ``support_phone_number``, ``support_hours`` and ``contact_url``
    - ``root_url``, the URL of the platform, without a trailing slash, from which a template builds absolute links
    - ``copyright``, with the current year

    Example, in a Django template::

        <p>{{ branding.corporate_name }}</p>
        <a href="mailto:{{ branding.support_email }}">{{ branding.support_email }}</a>

    The values come from ``smarter_settings`` and never from the request, because all requests share one cached copy.
    The platform answers on several hosts, such as those of its deployed LLMClients. A value that depended on the host
    of one request would appear in the pages and emails of the others.

    :param request: The request for which the template is rendered. Django requires the parameter, which is unused.
    :returns: A dictionary with one key, ``branding``, whose value is a dictionary of the values above.
    """

    @cache_results()
    @snake_case()
    def get_cached_context() -> SmarterDictType:
        """
        Read the brand from ``smarter_settings``.

        The result is cached.

        :returns: A dictionary with one key, ``branding``.
        """
        current_year = datetime.now().year
        root_url = smarter_settings.environment_url.rstrip("/")
        context = {
            "branding": {
                "root_url": root_url,
                "corporate_name": smarter_settings.platform_branding_corporate_name,
                "corporate_address": ", ".join(
                    filter(
                        None,
                        [
                            smarter_settings.platform_branding_address1,
                            smarter_settings.platform_branding_address2,
                            smarter_settings.platform_branding_city,
                            smarter_settings.platform_branding_state,
                            smarter_settings.platform_branding_postal_code,
                            smarter_settings.platform_branding_country,
                        ],
                    )
                ),
                "corporate_currency": smarter_settings.platform_branding_currency,
                "corporate_timezone": smarter_settings.platform_branding_timezone,
                "support_email": smarter_settings.platform_branding_support_email,
                "contact_url": smarter_settings.platform_branding_contact_url,
                "primary_contact": smarter_settings.platform_branding_primary_contact,
                "support_hours": smarter_settings.platform_branding_support_hours,
                "support_phone_number": smarter_settings.platform_branding_support_phone_number,
                "copyright": f"© 2023-{current_year} {smarter_settings.platform_branding_corporate_name}. All rights reserved.",
                "og_url": smarter_settings.platform_branding_marketing_site_url,
                "canonical_url": smarter_settings.environment_url,
                "og_image": urljoin(str(smarter_settings.platform_branding_cdn_url), "cms/img/smarter_og_image.png"),
                "url_facebook": smarter_settings.platform_branding_url_facebook,
                "url_twitter": smarter_settings.platform_branding_url_twitter,
                "url_linkedin": smarter_settings.platform_branding_url_linkedin,
                "url_slack": smarter_settings.platform_branding_url_slack,
                "smarter_logo": smarter_settings.platform_branding_logo,
                "smarter_app_name": smarter_settings.platform_branding_app_name,
                "smarter_product_name": smarter_settings.platform_branding_product_name,
                "smarter_product_description": smarter_settings.platform_branding_product_description,
                "smarter_marketing_site_url": smarter_settings.platform_branding_marketing_site_url,
                "smarter_home_url": "/",
                "smarter_project_website_url": str(smarter_settings.platform_branding_marketing_site_url).rstrip("/"),
                "smarter_project_cdn_url": str(smarter_settings.platform_branding_cdn_url).rstrip("/"),
                "smarter_project_docs_url": str(smarter_settings.platform_branding_docs_url).rstrip("/"),
                "smarter_project_blog_url": str(smarter_settings.platform_branding_blog_url).rstrip("/"),
                "logo_url": "images/logo/smarter-crop.png",
                "cdn_logo_url": urljoin(
                    str(smarter_settings.platform_branding_cdn_url).rstrip("/"), "images/logo/smarter-crop.png"
                ),
                "login_url": urljoin(smarter_settings.environment_url, "/login/"),
                "learn_url": str(smarter_settings.platform_branding_docs_url).rstrip("/"),
                "workbench_example_url": urljoin(smarter_settings.environment_url, "/workbench/"),
            }
        }
        logger.debug("cached branding context: %s", logging.SmarterFormattedText.json(context))
        return context

    return get_cached_context()
