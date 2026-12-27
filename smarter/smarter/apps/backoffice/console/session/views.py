"""
The web console's session api, ``GET /api/web/session/``.

It answers every request, signed in or not, with a
:class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`, and sets the CSRF cookie, so that the
single-page console can make its first POST, e.g. to sign in. See
:mod:`smarter.apps.backoffice.console.session.contract`.

This endpoint is part of Smarter's Django-React integration. See
:doc:`/smarter-framework/developer-reference/react-integration`.
"""

from datetime import datetime
from http import HTTPStatus
from typing import Optional
from urllib.parse import urljoin

from django.conf import settings
from django.http import HttpRequest, JsonResponse
from django.templatetags.static import static
from django.utils import translation
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie

from smarter.apps.backoffice.console.context_processors import sidebar_context
from smarter.apps.backoffice.console.dashboard.views.onboarding import (
    seen_onboarding_hints,
)
from smarter.apps.backoffice.console.dashboard.views.welcome import (
    WELCOME_SHOWN_SESSION_KEY,
    user_shows_welcome_at_startup,
    welcome_opens_at_sign_in,
)
from smarter.apps.backoffice.console.views.terminal_emulator.enabled import (
    server_logs_enabled,
    terminal_enabled,
)
from smarter.apps.backoffice.llmtool.extension.registry import update_count
from smarter.apps.core.account.auth.oauth import (
    github_oauth_enabled,
    google_oauth_enabled,
)
from smarter.apps.core.account.caching import get_cached_avatar_url
from smarter.apps.core.account.models import (
    User,
    UserProfile,
    get_resolved_user,
    user_administers_account,
)
from smarter.apps.core.account.models.user_profile import DEFAULT_PROFILE_IMAGE
from smarter.apps.core.platform.sam.apps import kind_is_enabled
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.conf import smarter_settings
from smarter.lib import logging
from smarter.lib.django.i18n import console_languages
from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active
from smarter.lib.typing import required

from .contract import (
    ConsoleAccount,
    ConsoleBadges,
    ConsoleBranding,
    ConsoleCookies,
    ConsoleFlags,
    ConsoleLanguage,
    ConsoleLanguageOption,
    ConsoleOnboarding,
    ConsoleSession,
    ConsoleSidebar,
    ConsoleSignIn,
    ConsoleUser,
    ConsoleWelcome,
)

logger = logging.getSmarterLogger(__name__)

LOGO_PATH = "images/logo/smarter-crop.png"
"""The logo's path on the project's CDN."""


def branding() -> ConsoleBranding:
    """
    Return the platform's branding, from ``smarter_settings``.

    :returns: The branding that the console shows.
    """
    address_parts = [
        smarter_settings.platform_branding_address1,
        smarter_settings.platform_branding_address2,
        smarter_settings.platform_branding_city,
        smarter_settings.platform_branding_state,
        smarter_settings.platform_branding_postal_code,
        smarter_settings.platform_branding_country,
    ]
    corporate_address = ", ".join(part for part in address_parts if part)
    corporate_name = smarter_settings.platform_branding_corporate_name
    current_year = datetime.now().year
    marketing_site_url = str(smarter_settings.platform_branding_marketing_site_url or "")
    legal_url = ""
    if marketing_site_url:
        legal_url = urljoin(marketing_site_url, "legal")
    cdn_url = str(smarter_settings.platform_branding_cdn_url).rstrip("/")
    return ConsoleBranding(
        product_name=smarter_settings.platform_branding_product_name,
        product_description=smarter_settings.platform_branding_product_description,
        corporate_name=corporate_name,
        corporate_address=corporate_address,
        support_email=smarter_settings.platform_branding_support_email or "",
        support_phone_number=smarter_settings.platform_branding_support_phone_number or "",
        support_hours=smarter_settings.platform_branding_support_hours or "",
        primary_contact=smarter_settings.platform_branding_primary_contact or "",
        contact_url=str(smarter_settings.platform_branding_contact_url or ""),
        copyright=f"© 2023-{current_year} {corporate_name}. All rights reserved.",
        url_facebook=str(smarter_settings.platform_branding_url_facebook or ""),
        url_twitter=str(smarter_settings.platform_branding_url_twitter or ""),
        url_linkedin=str(smarter_settings.platform_branding_url_linkedin or ""),
        url_slack=str(smarter_settings.platform_branding_url_slack or ""),
        logo_url=urljoin(cdn_url, LOGO_PATH),
        marketing_site_url=marketing_site_url,
        project_website_url=str(smarter_settings.platform_branding_marketing_site_url).rstrip("/"),
        project_docs_url=str(smarter_settings.platform_branding_docs_url).rstrip("/"),
        legal_url=legal_url,
        environment_url=str(smarter_settings.environment_url),
    )


def sign_in_options() -> ConsoleSignIn:
    """
    Return the ways to sign in or sign up that the sign-in pages offer.

    :returns: Which OAuth providers, sign-up, footer links and doodle are on.
    """
    return ConsoleSignIn(
        google=google_oauth_enabled(),
        github=github_oauth_enabled(),
        sign_up=switch_is_active(SmarterWaffleSwitches.ENABLE_ACCOUNT_REGISTRATION),
        footer_links=switch_is_active(SmarterWaffleSwitches.ENABLE_LOGIN_FOOTER_LINKS),
        doodle=switch_is_active(SmarterWaffleSwitches.ENABLE_DOODLE),
    )


def language() -> ConsoleLanguage:
    """
    Return the session's language, and every language the console offers.

    :returns: The language state, as LocaleMiddleware chose it for this request.
    """
    options = []
    for code, name in console_languages():
        options.append(ConsoleLanguageOption(code=code, name=name))
    current = translation.get_language() or settings.LANGUAGE_CODE
    return ConsoleLanguage(current=current, bidi=translation.get_language_bidi(), languages=options)


def cookies() -> ConsoleCookies:
    """
    Return the names and domain of Django's cookies.

    :returns: The CSRF and session cookie names, and their domain.
    """
    return ConsoleCookies(
        csrf_cookie_name=settings.CSRF_COOKIE_NAME,
        session_cookie_name=settings.SESSION_COOKIE_NAME,
        cookie_domain=settings.SESSION_COOKIE_DOMAIN or "",
    )


def flags(user: Optional[User]) -> ConsoleFlags:
    """
    Return the console's optional features, for this user.

    :param user: The signed-in user, or None.
    :returns: Which optional pages and widgets are on. The terminal is on only for a superuser.
    """
    is_superuser = user is not None and user.is_superuser
    return ConsoleFlags(
        connection=smarter_settings.app_connection_enable,
        customdomain=smarter_settings.app_customdomain_enable,
        guardrail=smarter_settings.app_guardrail_enable,
        interview=smarter_settings.app_interview_enable,
        catalog=smarter_settings.app_catalog_enable,
        storage=smarter_settings.app_storage_enable,
        llmclient=smarter_settings.app_llmclient_enable,
        llmhost=smarter_settings.app_llmhost_enable,
        llmtool=smarter_settings.app_llmtool_enable,
        mcpclient=smarter_settings.app_mcpclient_enable,
        orchestrator=smarter_settings.app_orchestrator_enable,
        provider=smarter_settings.app_provider_enable,
        proxy=smarter_settings.app_proxy_enable,
        secret=smarter_settings.app_secret_enable,
        vectorsearch=smarter_settings.app_vectorsearch_enable,
        vectorstore=smarter_settings.app_vectorstore_enable,
        manifest_drop_zone=smarter_settings.app_console_manifest_dropzone_enable,
        terminal=terminal_enabled() and is_superuser,
        passthrough=smarter_settings.app_proxy_enable,
        server_logs=server_logs_enabled(),
        did_you_know=switch_is_active(SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_DID_YOU_KNOW),
        react_debug_mode=switch_is_active(SmarterWaffleSwitches.ENABLE_REACTAPP_DEBUG_MODE),
    )


def selected_user_profile(user: User) -> Optional[UserProfile]:
    """
    Return the profile that the console acts as, for a user who can have several.

    :class:`smarter.apps.core.account.middleware.console.SmarterUserProfileSelectionMiddleware` chooses it.

    :param user: The signed-in user.
    :returns: The profile, or None for a user who has none.
    """
    try:
        return UserProfile.get_cached_object(user=user)
    except UserProfile.DoesNotExist:
        return None


def console_user(user: User, user_profile: Optional[UserProfile]) -> ConsoleUser:
    """
    Return the signed-in user, as the console shows them.

    :param user: The signed-in user.
    :param user_profile: Their selected profile, or None.
    :returns: Who they are, their avatar, and how many accounts they belong to.
    """
    if user_profile is not None:
        profile_image_url = get_cached_avatar_url(user_id=user.pk)
    else:
        profile_image_url = static(DEFAULT_PROFILE_IMAGE)
    # not cached, so that a profile in a newly joined account offers Change Profile at once.
    user_profile_count = UserProfile.objects.filter(user=user).count()
    return ConsoleUser(
        username=user.username,
        email=user.email or "",
        first_name=user.first_name or "",
        last_name=user.last_name or "",
        is_superuser=user.is_superuser,
        is_staff=user.is_staff,
        administers_account=user_administers_account(user, user_profile),
        profile_image_url=profile_image_url,
        user_profile_count=user_profile_count,
    )


def console_account(user_profile: Optional[UserProfile]) -> Optional[ConsoleAccount]:
    """
    Return the account that the console acts for, i.e. that of the profile that the user selected.

    :param user_profile: The selected profile, or None.
    :returns: The profile's account, or None.
    :raises ValueError: when the account has no account number.
    """
    if user_profile is None:
        return None
    account = user_profile.cached_account
    account_number = required(account.account_number, f"account {account.pk} account_number")
    return ConsoleAccount(account_number=account_number, name=account.company_name or "")


def welcome(request: HttpRequest, user: User) -> ConsoleWelcome:
    """
    Return the welcome dialog's state for the user.

    :param request: The request, whose session records whether the dialog was closed in this session.
    :param user: The signed-in user.
    :returns: Whether the dialog's Show at startup box is ticked, and whether the dialog opens by itself now: until the
        user first closes it, and from then on while the box is ticked, once per session.
    """
    show_at_startup = user_shows_welcome_at_startup(user.pk)
    opens_at_sign_in = welcome_opens_at_sign_in(user.pk)
    session = getattr(request, "session", None) or {}
    shown_this_session = session.get(WELCOME_SHOWN_SESSION_KEY, False)
    show = opens_at_sign_in and not shown_this_session
    return ConsoleWelcome(show_at_startup=show_at_startup, show=show)


def sidebar(user: User, console_flags: ConsoleFlags) -> ConsoleSidebar:
    """
    Return the sidebar's links, for the user.

    The urls are :func:`smarter.apps.backoffice.console.context_processors.sidebar_context`'s, which is cached. A link
    that the platform or the user doesn't have is None.

    :param user: The signed-in user.
    :param console_flags: The console's optional features, for the user.
    :returns: The links.
    """
    links = sidebar_context()["sidebar"]
    prompt_passthrough = links.get("prompt_passthrough") if console_flags.passthrough else None
    terminal = links.get("terminal") if console_flags.terminal else None
    infrastructure_resources = links["infrastructure_resources"] if user.is_superuser else None
    account = None
    users = None
    if user.is_staff or user.is_superuser:
        # .get(), since the links that the previous release cached don't have them.
        account = links.get("account")
        users = links.get("users")
    admin = links["admin"] if user.is_staff else None
    return ConsoleSidebar(
        dashboard=links["dashboard"],
        prompt_passthrough=prompt_passthrough,
        manifest_drop_zone=links.get("manifest_drop_zone"),
        terminal=terminal,
        providers=links.get("providers"),
        proxies=links.get("proxies"),
        llmhost=links.get("llmhost"),
        llmhostcompute=links.get("llmhostcompute"),
        workbench=links["workbench"],
        orchestrators=links.get("orchestrators"),
        api_keys=links["api_keys"],
        cli_activity=links["cli_activity"],
        reports=links["reports"],
        custom_domains=links.get("custom_domains"),
        extensions=links.get("extensions"),
        plugins=links.get("plugins"),
        approvals=links.get("approvals"),
        mcpclients=links.get("mcpclients"),
        connections=links.get("connections"),
        vectorsearches=links.get("vectorsearches"),
        vectorstores=links.get("vectorstores"),
        budgets=links["budgets"],
        guardrails=links.get("guardrails"),
        secrets=links.get("secrets"),
        interviews=links.get("interviews"),
        catalogs=links.get("catalogs"),
        databases=links.get("databases"),
        file_stores=links.get("file_stores"),
        app_builder=links.get("app_builder"),
        example_manifests=links["example_manifests"],
        openapi=links["openapi"],
        json_schemas=links["json_schemas"],
        infrastructure_resources=infrastructure_resources,
        account=account,
        users=users,
        admin=admin,
    )


def sam_kinds() -> list[str]:
    """
    Return every SAM kind that this platform enables, sorted by name, for the console's docs pages.

    :returns: The kinds, e.g. ``["Account", "ApiConnection", ...]``.
    """
    kinds = []
    for kind in SAMKinds.all():
        # a kind whose SAM app is disabled has no docs pages. See smarter.apps.core.platform.sam.apps.
        if kind_is_enabled(kind):
            kinds.append(kind)
    return sorted(kinds)


def console_session(request: HttpRequest) -> ConsoleSession:
    """
    Everything the console needs to start, for the request's user.

    :param request: The request.
    :returns: The session. Without a signed-in user, its user, account, onboarding, welcome, badges
        and sidebar are None.
    """
    resolved_user = get_resolved_user(request.user) if hasattr(request, "user") else None
    user = None
    if isinstance(resolved_user, User) and resolved_user.is_authenticated:
        user = resolved_user

    session = ConsoleSession(
        is_authenticated=user is not None,
        version=str(smarter_settings.version),
        branding=branding(),
        sign_in=sign_in_options(),
        language=language(),
        cookies=cookies(),
        flags=flags(user),
        sam_kinds=sam_kinds(),
        user=None,
        account=None,
        onboarding=None,
        welcome=None,
        badges=None,
        sidebar=None,
    )
    if user is None:
        return session

    user_profile = selected_user_profile(user)
    extension_updates = update_count() if user.is_superuser else 0
    session.user = console_user(user, user_profile)
    session.account = console_account(user_profile)
    session.onboarding = ConsoleOnboarding(
        enabled=switch_is_active(SmarterWaffleSwitches.ENABLE_WEB_CONSOLE_ONBOARDING_HINTS),
        seen=seen_onboarding_hints(user.pk),
    )
    session.welcome = welcome(request, user)
    session.badges = ConsoleBadges(extension_updates=extension_updates)
    session.sidebar = sidebar(user, session.flags)
    return session


@method_decorator(never_cache, name="dispatch")
@method_decorator(ensure_csrf_cookie, name="dispatch")
class ConsoleSessionView(View):
    """
    ``GET /api/web/session/``: the console's session, for any request.

    It is a GET, so that the console can call it before it has a CSRF token, and it sets the CSRF
    cookie. It is never cached: it describes the request's own user.
    """

    http_method_names = ["get"]

    def get(self, request: HttpRequest, *args, **kwargs) -> JsonResponse:
        """
        Return the console's session for the request's user.

        :param request: The request.
        :returns: A :class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`, as JSON.
        """
        session = console_session(request)
        logger.debug(
            "authenticated: %s",
            session.is_authenticated,
        )
        return JsonResponse(session.to_json(), status=HTTPStatus.OK)
