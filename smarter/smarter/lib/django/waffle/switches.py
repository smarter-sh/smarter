"""
The waffle switches of the platform, with their descriptions and default states.

An administrator changes a switch in the Django admin, and the change takes effect within seconds and without a
deployment. The platform has switches for two purposes:

- **Logging.** Most subsystems have a ``..._LOGGING`` switch, which enables their messages below WARNING level.
- **Features.** The ``ENABLE_...`` and ``ALLOW_...`` switches control middleware and optional features.

:class:`SmarterWaffleSwitches` defines all of them. Code always refers to a switch by its attribute, never by its name
as text, so that a misspelled name is detected.
"""

from dataclasses import dataclass


# pylint: disable=C0115
@dataclass(frozen=True)
class SmarterWaffleSwitch:
    """
    The definition of a waffle switch: its name, its description and its default state.

    ``manage.py initialize_waffle`` creates the switch in the database from this definition. Afterwards, only the
    database determines its state, so a change of ``default`` doesn't affect existing installations.
    """

    name: str
    """The name of the switch in the database, e.g. ``log_api``."""

    comment: str
    """The description of the switch, which the Django admin shows."""

    default: bool
    """Whether the switch is active when it is created."""

    def to_json(self) -> dict[str, str | bool]:
        """
        Return the definition as a dictionary, e.g. for a log message.

        :returns: The ``name``, ``comment`` and ``default`` of the switch.
        """
        return {
            "name": self.name,
            "comment": self.comment,
            "default": self.default,
        }


class SmarterWaffleSwitches:
    """
    The names and definitions of all waffle switches.

    Each deployment creates the switches that don't yet exist in the database. Only switches that are defined in this
    class can be used. To add a switch, add an attribute with its name, and an entry in :attr:`switches` with its
    definition.

    **Example**

    .. code-block:: python

        from smarter.lib.django.waffle import SmarterWaffleSwitches, switch_is_active

        if switch_is_active(SmarterWaffleSwitches.API_LOGGING):
            print("API logging is enabled.")
    """

    _all: list[str] = []
    """The cached value of :attr:`all`."""

    _all_set: frozenset[str] = frozenset()
    """The cached value of :attr:`all_set`."""

    ALLOW_API_GET = "allow_api_get"
    """Allows ``GET`` requests to API endpoints that otherwise accept only ``POST``."""

    ACCOUNT_LOGGING = "log_account"
    """Enables logging in ``smarter.apps.core.account``."""

    ACCOUNT_MIXIN_LOGGING = "log_account_mixin"
    """Enables logging in :class:`smarter.apps.core.account.mixins.account.AccountMixin`."""

    API_LOGGING = "log_api"
    """Enables logging in ``smarter.apps.backoffice.api``."""

    CACHE_LOGGING = "log_caching"
    """Enables logging of cache operations, including hits, misses and errors."""

    CONNECTION_LOGGING = "log_connection"
    """Enables logging in ``smarter.apps.backoffice.connection``."""

    CUSTOM_DOMAIN_LOGGING = "log_customdomain"
    """Enables logging in ``smarter.apps.core.customdomain``."""

    DOODLE_LOGGING = "log_doodle"
    """Enables logging in ``smarter.apps.frontoffice.doodle``."""

    GUARDRAIL_LOGGING = "log_guardrail"
    """Enables logging in ``smarter.apps.backoffice.guardrail``."""

    PROMPT_LOGGING = "log_prompt"
    """Enables logging in ``smarter.apps.backoffice.prompt``."""

    PROXY_LOGGING = "log_proxy"
    """Enables logging in ``smarter.apps.backoffice.proxy``."""

    CHATAPP_LOGGING = "log_chatapp"
    """Enables debug messages of the chat component in the browser console."""

    LLM_CLIENT_LOGGING = "log_llmclient"
    """Enables logging in ``smarter.apps.frontoffice.llmclient``."""

    LLM_CLIENT_HELPER_LOGGING = "log_llmclienthelper"
    """Enables logging in the ``LLMClientHelper`` class of ``smarter.apps.frontoffice.llmclient``."""

    LLM_HOST_LOGGING = "log_llm_host"
    """Enables logging in ``smarter.apps.backoffice.llmhost``."""

    INFRASTRUCTURE_LOGGING = "log_infrastructure"
    """Enables logging in ``smarter.apps.core.infrastructure``."""

    EXTENSION_LOGGING = "log_extension"
    """Enables logging in ``smarter.apps.backoffice.llmtool.extension``."""

    MCPCLIENT_LOGGING = "log_mcpclient"
    """Enables logging in ``smarter.apps.backoffice.mcpclient``."""

    MCPSERVER_LOGGING = "log_mcpserver"
    """Enables logging in ``smarter.apps.backoffice.mcpserver``."""

    ORCHESTRATOR = "log_orchestrator"
    """Enables logging in ``smarter.apps.backoffice.orchestrator``."""

    SECRET_LOGGING = "log_secret"
    """Enables logging in ``smarter.apps.core.secret``."""

    VECTORSEARCH_LOGGING = "log_vectorsearch"
    """Enables logging in ``smarter.apps.backoffice.vectorsearch``."""

    VECTORSTORE_LOGGING = "log_vectorstore"
    """Enables logging in ``smarter.apps.backoffice.vectorstore``."""

    CSRF_SUPPRESS_FOR_LLM_CLIENTS = "disable_csrf_middleware_for_llmclients"
    """Disables CSRF protection for the prompt endpoints of LLMClients."""

    ENABLE_DEBUG_MODE = "enable_debug_mode"
    """Enables debug mode for the entire platform, which can include additional logging and diagnostic information."""

    ENABLE_JOURNAL = "enable_journal"
    """Enables the journal, which records API commands and prompts."""

    ENABLE_OAUTH2 = "enable_oauth2"
    """Enables OAuth2 authentication."""

    ENABLE_ACCOUNT_REGISTRATION = "enable_account_registration"
    """Enables the account registration link."""

    ENABLE_LOGIN_FOOTER_LINKS = "enable_login_footer_links"
    """Enables additional links in the footer of the login page, e.g. "Legal" and "Contact"."""

    ENABLE_MULTITENANT_AUTHENTICATION = "enable_multitenant_authentication"
    """Enables multi-tenant authentication, for hosted platforms."""

    ENABLE_MIDDLEWARE_SENSITIVE_FILES = "enable_middleware_block_sensitive_files"
    """Enables ``SmarterBlockSensitiveFilesMiddleware``, which blocks requests for sensitive files."""

    ENABLE_MIDDLEWARE_EXCESSIVE_404 = "enable_middleware_block_excessive_404"
    """Enables ``SmarterBlockExcessive404Middleware``, which blocks clients that cause too many 404 responses."""

    ENABLE_MIDDLEWARE_CORS = "enable_middleware_cors"
    """Enables ``SmarterCorsMiddleware``, which adds CORS headers to responses."""

    ENABLE_MIDDLEWARE_CSRF = "enable_middleware_csrf"
    """Enables CSRF protection."""

    ENABLE_MIDDLEWARE_HTML_MINIFY = "enable_middleware_html_minify"
    """Enables ``HTMLMinifyMiddleware``, which removes comments from HTML responses."""

    ENABLE_DOODLE = "enable_doodle"
    """
    Enables the Doodle, an illustration on the login page that changes daily.

    If the switch is inactive, the default illustration is displayed.
    """

    ENABLE_DOODLE_AI_CREDIT = "enable_doodle_ai_credit"
    """Displays a credit instead of the project description below a Doodle that an LLMClient selected or drew."""

    ENABLE_DOODLE_AUTO_APPROVE = "enable_doodle_auto_approve"
    """Publishes Doodles that the Smarter Doodle Artist drew without approval by a superuser."""

    ENABLE_DOODLE_LLM_ARTWORK = "enable_doodle_llm_artwork"
    """
    Permits the Smarter Doodle Editor to select a holiday without a theme.

    The Smarter Doodle Artist then draws an illustration for it.
    """

    ENABLE_DOODLE_TRENDS = "enable_doodle_trends"
    """Provides the Smarter Doodle Editor with the most-read Wikipedia articles of each region."""

    ENABLE_DOODLE_LLM_EDITOR = "enable_doodle_llm_editor"
    """Enables the Smarter Doodle Editor, an LLMClient that selects the daily Doodle for each region."""

    ENABLE_DOODLE_ANIMATION = "enable_doodle_animation"
    """
    Enables animated Doodles.

    If the switch is inactive, a still image is displayed.
    """

    ENABLE_DOODLE_CAPTION = "enable_doodle_caption"
    """Enables the caption of a themed Doodle and its link, e.g. "Happy Diwali!"."""

    ENABLE_DOODLE_REGIONAL = "enable_doodle_regional"
    """
    Enables regional Doodles, which are selected by the time zone of the browser.

    If the switch is inactive, the global Doodle is displayed to all visitors.
    """

    ENABLE_WEB_CONSOLE_DID_YOU_KNOW = "enable_web_console_did_you_know"
    """Enables the daily "Did you know?" note below the title of the web console."""

    ENABLE_WEB_CONSOLE_ONBOARDING_HINTS = "enable_web_console_onboarding_hints"
    """Enables the onboarding hints for new users and the guided tour of the workbench."""

    ENABLE_WEB_CONSOLE_SERVER_LOGS = "enable_web_console_server_logs"
    """Enables ``SmarterRequestLogContextMiddleware``, which adds the context of the request to log records."""

    ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR = "enable_middleware_smarter_json_error"
    """Enables ``SmarterJsonErrorMiddleware``, which converts error responses to JSON for clients that request JSON."""

    ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH = "enable_middleware_smarter_token_auth"
    """Enables ``SmarterTokenAuthenticationMiddleware``, which authenticates API requests with an API key."""

    ENABLE_MIDDLEWARE_SECURITY = "enable_middleware_security"
    """Enables ``SmarterSecurityMiddleware``, which rejects requests for unknown hosts."""

    ENABLE_REACTAPP_DEBUG_MODE = "enable_reactapp_debug_mode"
    """Enables debug mode in the chat component."""

    ENABLE_PLUGIN_FUZZY_MATCHING = "enable_plugin_fuzzy_matching"
    """Enables typo-tolerant matching of the search terms of plugin selectors, based on the Levenshtein distance."""

    ENABLE_PLUGIN_THESAURUS_MATCHING = "enable_plugin_thesaurus_matching"
    """Enables matching of synonyms of the search terms of plugin selectors, based on the WordNet thesaurus."""

    ENABLE_NEW_USER_PASSWORD_EMAIL = "enable_new_user_password_email"
    """Enables the email that sends new users their password."""

    ENABLE_SLACK_INVITATION_EMAIL = "enable_slack_invitation_email"
    """Enables the Celery Beat task that invites account contacts to the Slack workspace two days after the welcome email."""

    ENABLE_SMARTER_PAGE_CACHING = "enable_smarter_page_caching"
    """Enables the :func:`~smarter.lib.django.views.smarter_cache_page_by_user` decorator."""

    ENABLE_LLMCLIENT_ENDPOINTS_PAGE = "llmclient_enable_endpoints_page"
    """Enables the HTML page that is displayed when a browser opens an endpoint of a deployed LLMClient."""

    ENABLE_FORMATTED_LOGGING = "enable_formatted_logging"
    """Enables ANSI colors in log messages."""

    MANIFEST_LOGGING = "log_manifest_brokers"
    """Enables logging of the initialization, validation and processing of manifests."""

    MIDDLEWARE_LOGGING = "log_middleware"
    """Enables logging in middleware."""

    PLUGIN_LOGGING = "log_plugin"
    """Enables logging in ``smarter.apps.backoffice.llmtool.plugin``."""

    PROVIDER_LOGGING = "log_provider"
    """Enables logging in ``smarter.apps.backoffice.provider``."""

    REQUEST_MIXIN_LOGGING = "log_request_mixin"
    """Enables logging in ``SmarterRequestMixin``."""

    RECEIVER_LOGGING = "log_receivers"
    """Enables logging in signal receivers."""

    TASK_LOGGING = "log_tasks"
    """Enables logging in Celery tasks."""

    VALIDATOR_LOGGING = "log_validators"
    """Enables logging in the validators of model fields."""

    VIEW_LOGGING = "log_views"
    """Enables logging in views."""

    switches = {
        ALLOW_API_GET: SmarterWaffleSwitch(
            name=ALLOW_API_GET,
            comment="Allows GET requests to the API endpoints, which are normally restricted to POST requests.",
            default=False,
        ),
        ACCOUNT_LOGGING: SmarterWaffleSwitch(
            name=ACCOUNT_LOGGING,
            comment="Enables logging throughout the smarter.app.account namespace.",
            default=False,
        ),
        ACCOUNT_MIXIN_LOGGING: SmarterWaffleSwitch(
            name=ACCOUNT_MIXIN_LOGGING,
            comment="Enables logging within the smarter.apps.core.account.mixins.account.AccountMixin class.",
            default=False,
        ),
        API_LOGGING: SmarterWaffleSwitch(
            name=API_LOGGING,
            comment="Enables logging throughout the smarter.api namespace.",
            default=True,
        ),
        CACHE_LOGGING: SmarterWaffleSwitch(
            name=CACHE_LOGGING,
            comment="Enables detailed logging for caching operations including cache hits, misses, and errors.",
            default=False,
        ),
        PROMPT_LOGGING: SmarterWaffleSwitch(
            name=PROMPT_LOGGING,
            comment="Enables logging throughout the smarter.app.prompt namespace.",
            default=True,
        ),
        PROXY_LOGGING: SmarterWaffleSwitch(
            name=PROXY_LOGGING,
            comment="Enables logging throughout the smarter.app.proxy namespace.",
            default=True,
        ),
        CHATAPP_LOGGING: SmarterWaffleSwitch(
            name=CHATAPP_LOGGING,
            comment="For the React Prompt UI component. Enables debug-level javascript console logging inside the browser",
            default=True,
        ),
        LLM_CLIENT_LOGGING: SmarterWaffleSwitch(
            name=LLM_CLIENT_LOGGING,
            comment="Enables logging throughout the smarter.app.llmclient namespace.",
            default=True,
        ),
        CONNECTION_LOGGING: SmarterWaffleSwitch(
            name=CONNECTION_LOGGING,
            comment="Enables logging throughout the smarter.app.connection namespace.",
            default=True,
        ),
        CUSTOM_DOMAIN_LOGGING: SmarterWaffleSwitch(
            name=CUSTOM_DOMAIN_LOGGING,
            comment="Enables logging throughout the smarter.app.customdomain namespace.",
            default=True,
        ),
        DOODLE_LOGGING: SmarterWaffleSwitch(
            name=DOODLE_LOGGING,
            comment="Enables logging throughout the smarter.app.doodle namespace.",
            default=True,
        ),
        GUARDRAIL_LOGGING: SmarterWaffleSwitch(
            name=GUARDRAIL_LOGGING,
            comment="Enables logging throughout the smarter.app.guardrail namespace",
            default=True,
        ),
        LLM_HOST_LOGGING: SmarterWaffleSwitch(
            name=LLM_HOST_LOGGING,
            comment="Enables logging throughout the smarter.app.llmhost namespace.",
            default=True,
        ),
        INFRASTRUCTURE_LOGGING: SmarterWaffleSwitch(
            name=INFRASTRUCTURE_LOGGING,
            comment="Enables logging throughout the smarter.app.infrastructure namespace.",
            default=True,
        ),
        EXTENSION_LOGGING: SmarterWaffleSwitch(
            name=EXTENSION_LOGGING,
            comment="Enables logging throughout the smarter.apps.backoffice.llmtool.extension namespace.",
            default=True,
        ),
        MCPCLIENT_LOGGING: SmarterWaffleSwitch(
            name=MCPCLIENT_LOGGING,
            comment="Enables logging throughout the smarter.app.mcpclient namespace.",
            default=True,
        ),
        MCPSERVER_LOGGING: SmarterWaffleSwitch(
            name=MCPSERVER_LOGGING,
            comment="Enables logging throughout the smarter.app.mcpserver namespace.",
            default=True,
        ),
        ORCHESTRATOR: SmarterWaffleSwitch(
            name=ORCHESTRATOR,
            comment="Enables logging throughout the smarter.app.orchestrator namespace.",
            default=True,
        ),
        SECRET_LOGGING: SmarterWaffleSwitch(
            name=SECRET_LOGGING,
            comment="Enables logging throughout the smarter.app.secret namespace.",
            default=True,
        ),
        VECTORSEARCH_LOGGING: SmarterWaffleSwitch(
            name=VECTORSEARCH_LOGGING,
            comment="Enables logging throughout the smarter.app.vectorsearch namespace.",
            default=True,
        ),
        VECTORSTORE_LOGGING: SmarterWaffleSwitch(
            name=VECTORSTORE_LOGGING,
            comment="Enables logging throughout the smarter.app.vectorstore namespace.",
            default=True,
        ),
        LLM_CLIENT_HELPER_LOGGING: SmarterWaffleSwitch(
            name=LLM_CLIENT_HELPER_LOGGING,
            comment="Enables logging within the smarter.apps.frontoffice.llmclient.model.LLMClientHelper class.",
            default=False,
        ),
        CSRF_SUPPRESS_FOR_LLM_CLIENTS: SmarterWaffleSwitch(
            name=CSRF_SUPPRESS_FOR_LLM_CLIENTS,
            comment="Disables CSRF middleware checks for prompt completion endpoints.",
            default=False,
        ),
        ENABLE_DEBUG_MODE: SmarterWaffleSwitch(
            name=ENABLE_DEBUG_MODE,
            comment="Enables debug mode for the entire Smarter application, which may include additional logging and diagnostic information.",
            default=False,
        ),
        ENABLE_JOURNAL: SmarterWaffleSwitch(
            name=ENABLE_JOURNAL,
            comment=(
                "Enables the Smarter Journal feature, the audit trail of every api command and prompt. On by default, "
                "so that a new platform keeps one from the start."
            ),
            default=True,
        ),
        ENABLE_OAUTH2: SmarterWaffleSwitch(
            name=ENABLE_OAUTH2,
            comment="Enables OAuth2 authentication support.",
            default=False,
        ),
        ENABLE_SMARTER_PAGE_CACHING: SmarterWaffleSwitch(
            name="enable_smarter_page_caching",
            comment="Enables the Smarter user-based page caching decorator for user-facing pages to improve performance.",
            default=True,
        ),
        ENABLE_ACCOUNT_REGISTRATION: SmarterWaffleSwitch(
            name=ENABLE_ACCOUNT_REGISTRATION,
            comment="Enables account registration link.",
            default=False,
        ),
        ENABLE_LOGIN_FOOTER_LINKS: SmarterWaffleSwitch(
            name=ENABLE_LOGIN_FOOTER_LINKS,
            comment="Enables additional links in the login page footer, such as 'Legal' and 'Contact'.",
            default=False,
        ),
        ENABLE_MULTITENANT_AUTHENTICATION: SmarterWaffleSwitch(
            name=ENABLE_MULTITENANT_AUTHENTICATION,
            comment="Enables multi-tenant authentication support for hosted Smarter platforms.",
            default=False,
        ),
        ENABLE_MIDDLEWARE_SENSITIVE_FILES: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_SENSITIVE_FILES,
            comment="Enables SmarterBlockSensitiveFilesMiddleware",
            default=True,
        ),
        ENABLE_MIDDLEWARE_EXCESSIVE_404: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_EXCESSIVE_404,
            comment="Enables SmarterBlockExcessive404Middleware",
            default=True,
        ),
        ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_SMARTER_TOKEN_AUTH,
            comment="Enables SmarterTokenAuthenticationMiddleware, which provides token-based authentication for API endpoints.",
            default=True,
        ),
        ENABLE_MIDDLEWARE_CORS: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_CORS,
            comment="Enables SmarterCorsMiddleware",
            default=True,
        ),
        ENABLE_MIDDLEWARE_CSRF: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_CSRF,
            comment="Enables Django's built-in CSRF middleware for enhanced security against cross-site request forgery attacks.",
            default=True,
        ),
        ENABLE_MIDDLEWARE_HTML_MINIFY: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_HTML_MINIFY,
            comment="Enables HTML minification for responses with 'text/html' content type using BeautifulSoup, while skipping minification for certain paths and content types to avoid issues with non-HTML responses.",
            default=True,
        ),
        ENABLE_DOODLE: SmarterWaffleSwitch(
            name=ENABLE_DOODLE,
            comment=(
                "Enables the Doodle, the sign-in page's illustration of the day. "
                "Inactive, the page shows the plain base scene."
            ),
            default=True,
        ),
        ENABLE_DOODLE_AI_CREDIT: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_AI_CREDIT,
            comment=(
                "Enables the credit below a doodle that a Smarter AI application chose or drew, "
                "in place of the project's description."
            ),
            default=True,
        ),
        ENABLE_DOODLE_AUTO_APPROVE: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_AUTO_APPROVE,
            comment=(
                "Shows a doodle that the Smarter Doodle Artist drew without a superuser's approval " "in the admin."
            ),
            default=False,
        ),
        ENABLE_DOODLE_LLM_ARTWORK: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_LLM_ARTWORK,
            comment=(
                "Lets the Smarter Doodle Editor choose a holiday that the catalog has no theme for, "
                "which the Smarter Doodle Artist draws."
            ),
            default=True,
        ),
        ENABLE_DOODLE_TRENDS: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_TRENDS,
            comment=(
                "Tells the Smarter Doodle Editor what each region is reading about on Wikipedia, "
                "for today and tomorrow."
            ),
            default=True,
        ),
        ENABLE_DOODLE_LLM_EDITOR: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_LLM_EDITOR,
            comment="Lets the Smarter Doodle Editor, an LLMClient, choose each region's doodle of each new day.",
            default=True,
        ),
        ENABLE_DOODLE_ANIMATION: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_ANIMATION,
            comment="Enables the Doodle's animations. Inactive, every doodle is a still image.",
            default=True,
        ),
        ENABLE_DOODLE_CAPTION: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_CAPTION,
            comment="Enables the caption below a themed Doodle, e.g. Happy Diwali!, and its link.",
            default=True,
        ),
        ENABLE_DOODLE_REGIONAL: SmarterWaffleSwitch(
            name=ENABLE_DOODLE_REGIONAL,
            comment=(
                "Enables regional doodles, by the browser's time zone. "
                "Inactive, every visitor sees the global doodle."
            ),
            default=True,
        ),
        ENABLE_WEB_CONSOLE_DID_YOU_KNOW: SmarterWaffleSwitch(
            name=ENABLE_WEB_CONSOLE_DID_YOU_KNOW,
            comment="Enables the Did you know? note, a fact of the day about The Smarter Project, below the web console's title.",
            default=True,
        ),
        ENABLE_WEB_CONSOLE_ONBOARDING_HINTS: SmarterWaffleSwitch(
            name=ENABLE_WEB_CONSOLE_ONBOARDING_HINTS,
            comment=(
                "Enables the onboarding hints, which point a new user from the sidebar to the Get Weather "
                "LLMClient, and the workbench's guided tour."
            ),
            default=True,
        ),
        ENABLE_WEB_CONSOLE_SERVER_LOGS: SmarterWaffleSwitch(
            name=ENABLE_WEB_CONSOLE_SERVER_LOGS,
            comment="Enables SmarterRequestLogContextMiddleware, which adds request-specific context to log records for enhanced logging capabilities.",
            default=True,
        ),
        ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_SMARTER_JSON_ERROR,
            comment="Enables SmarterJsonErrorMiddleware, which converts error responses to JSON format when the client expects JSON.",
            default=True,
        ),
        ENABLE_MIDDLEWARE_SECURITY: SmarterWaffleSwitch(
            name=ENABLE_MIDDLEWARE_SECURITY,
            comment="Enables SmarterSecurityMiddleware",
            default=True,
        ),
        ENABLE_REACTAPP_DEBUG_MODE: SmarterWaffleSwitch(
            name=ENABLE_REACTAPP_DEBUG_MODE,
            comment="Enables React app debug mode within the Smarter React Prompt component.",
            default=False,
        ),
        ENABLE_LLMCLIENT_ENDPOINTS_PAGE: SmarterWaffleSwitch(
            name=ENABLE_LLMCLIENT_ENDPOINTS_PAGE,
            comment=(
                "Enables the page that a browser receives from a GET of a deployed LLMClient's endpoints: its "
                "curl commands, its manifest and The Smarter Project. Inactive, a GET is the api's, a 405."
            ),
            default=False,
        ),
        ENABLE_PLUGIN_FUZZY_MATCHING: SmarterWaffleSwitch(
            name=ENABLE_PLUGIN_FUZZY_MATCHING,
            comment="Enables typo tolerant (Levenshtein distance) matching of plugin selector search terms.",
            default=True,
        ),
        ENABLE_PLUGIN_THESAURUS_MATCHING: SmarterWaffleSwitch(
            name=ENABLE_PLUGIN_THESAURUS_MATCHING,
            comment="Enables synonym (WordNet thesaurus) matching of plugin selector search terms.",
            default=True,
        ),
        ENABLE_NEW_USER_PASSWORD_EMAIL: SmarterWaffleSwitch(
            name=ENABLE_NEW_USER_PASSWORD_EMAIL,
            comment="Enables sending textemail with password to new users.",
            default=False,
        ),
        ENABLE_SLACK_INVITATION_EMAIL: SmarterWaffleSwitch(
            name=ENABLE_SLACK_INVITATION_EMAIL,
            comment="Enables the Celery Beat task that invites account contacts to the Slack workspace, two days after their welcome email.",
            default=False,
        ),
        ENABLE_FORMATTED_LOGGING: SmarterWaffleSwitch(
            name=ENABLE_FORMATTED_LOGGING,
            comment="Enables formatted logging with ANSI color codes for enhanced readability in logs.",
            default=True,
        ),
        MANIFEST_LOGGING: SmarterWaffleSwitch(
            name=MANIFEST_LOGGING,
            comment="Enables detailed diagnostic logging for manifest initialization, validation and brokered operations.",
            default=True,
        ),
        MIDDLEWARE_LOGGING: SmarterWaffleSwitch(
            name=MIDDLEWARE_LOGGING,
            comment="Enables detailed diagnostic logging for all middleware operations.",
            default=False,
        ),
        PLUGIN_LOGGING: SmarterWaffleSwitch(
            name=PLUGIN_LOGGING,
            comment="Enables logging throughout the smarter.app.plugin namespace.",
            default=True,
        ),
        PROVIDER_LOGGING: SmarterWaffleSwitch(
            name=PROVIDER_LOGGING,
            comment="Enables logging throughout the smarter.app.provider namespace.",
            default=True,
        ),
        REQUEST_MIXIN_LOGGING: SmarterWaffleSwitch(
            name=REQUEST_MIXIN_LOGGING,
            comment="Enables detailed diagnostic logging for the SmarterRequestMixin class.",
            default=False,
        ),
        RECEIVER_LOGGING: SmarterWaffleSwitch(
            name=RECEIVER_LOGGING,
            comment="Enables logging in all Django signal receivers throughout the Smarter codebase.",
            default=True,
        ),
        TASK_LOGGING: SmarterWaffleSwitch(
            name=TASK_LOGGING,
            comment="Enables logging in all Celery tasks throughout the Smarter codebase.",
            default=True,
        ),
        VALIDATOR_LOGGING: SmarterWaffleSwitch(
            name=VALIDATOR_LOGGING,
            comment="Enables logging in all Django model field validators throughout the Smarter codebase.",
            default=False,
        ),
        VIEW_LOGGING: SmarterWaffleSwitch(
            name=VIEW_LOGGING,
            comment="Enables logging in all Django views throughout the Smarter codebase.",
            default=True,
        ),
    }

    @property
    def all(self) -> list[str]:
        """
        The names of all switches, sorted by attribute name.

        :returns: The names.
        """
        if not self._all:
            names = []
            for attr in dir(self):
                if not attr.isupper():
                    continue
                value = getattr(self, attr)
                if isinstance(value, str):
                    names.append(value)
            self._all = names
        return self._all

    @property
    def all_set(self) -> frozenset[str]:
        """
        The names of all switches as a set, for efficient membership tests.

        :returns: The names.
        """
        if not self._all_set:
            self._all_set = frozenset(self.all)
        return self._all_set


smarter_waffle_switches = SmarterWaffleSwitches()
"""The shared instance of :class:`SmarterWaffleSwitches`."""

__all__ = ["SmarterWaffleSwitches", "smarter_waffle_switches"]
