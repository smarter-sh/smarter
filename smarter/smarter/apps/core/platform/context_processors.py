"""
The context processors of the platform app, which every page's template context may use.

Each is registered in ``TEMPLATES['OPTIONS']['context_processors']`` in Django's settings.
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


def branding(request: "HttpRequest") -> SmarterDictType:
    """
    Provides organization-specific branding context for dashboard templates.

    This context processor injects a comprehensive set of branding and support variables into the template context for all pages inheriting from ``base.html``. These variables ensure that consistent corporate identity, contact, and support information are available throughout the dashboard user interface.

    The context includes:

    - The root URL of the application, suitable for constructing absolute links.
    - Support contact details, such as phone number and email address, for user assistance.
    - Corporate name and physical address, for legal and informational display.
    - General contact information and published support hours.
    - A copyright notice, dynamically including the current year and corporate name.
    - Social media profile URLs (Facebook, Twitter, LinkedIn) for brand presence and outreach.

    All values are sourced from Django settings, allowing for easy customization and environment-specific overrides.

    Example usage in a Django template::

        {{ branding.corporate_name }}
        {{ branding.support_email }}
        {{ branding.copyright }}

    This processor is intended to be added to the ``TEMPLATES['OPTIONS']['context_processors']`` list in your Django settings, making the ``branding`` context variable available in all templates rendered by Django that inherit from ``base.html``.
    """

    @cache_results()
    @snake_case()
    def get_cached_context() -> SmarterDictType:
        current_year = datetime.now().year
        root_url = request.build_absolute_uri("/").rstrip("/")
        context = {
            "branding": {
                "canonical": request.path,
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
                "workbench_exmample_url": urljoin(smarter_settings.environment_url, "/workbench/"),
            }
        }
        logger.debug("cached branding context: %s", logging.SmarterFormattedText.json(context))
        return context

    return get_cached_context()
