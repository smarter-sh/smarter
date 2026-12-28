"""
The contract of the web console's session api, ``GET /api/web/session/``, as Pydantic models.

The single-page console (:doc:`ADR-035 </adr/035-single-page-app>`) calls it when it starts, and again
after the user signs in, signs out or changes profile. It replaces what Django's context processors and
the React apps' template tags put into each server-rendered page: who the user is, the account that the
console acts for, the platform's branding, which sign-in options and features are on, the languages, the SAM kinds,
and the state of the welcome dialog and onboarding hints. The JSON is camelCase.

A request without a signed-in user gets a :class:`ConsoleSession` whose ``user``, ``account``,
``onboarding``, ``welcome``, ``badges`` and ``sidebar`` are ``null``: what the sign-in pages need, and nothing about
any user.

``manage.py export_console_session_schema`` writes the models' JSON Schema to
``console-session.schema.json``, beside this module, from which ``@smarter/console`` generates its
TypeScript types (``make console-session-contract``). A test fails if the committed schema is out of date.
"""

from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field
from pydantic.json_schema import JsonSchemaMode, models_json_schema

from smarter.apps.core.platform.console.contract import ConsoleSessionModel
from smarter.lib import json
from smarter.lib.json_schema import smarter_schema_id
from smarter.lib.typing import SmarterDictType

SCHEMA_PATH = Path(__file__).parent / "console-session.schema.json"
"""The committed JSON Schema of the contract."""
SCHEMA_ID = smarter_schema_id("console-session.schema.json")
"""The ``$id`` of the committed JSON Schema."""


class ConsoleBranding(ConsoleSessionModel):
    """The platform's identity and contacts, which the console shows in its header, footer and sign-in pages."""

    product_name: str = Field(..., description="The product's name, e.g. The Smarter Project.")
    product_description: str = Field(..., description="A one-sentence description of the product.")
    corporate_name: str = Field(..., description="The organization that runs this platform.")
    corporate_address: str = Field(..., description="Its postal address, on one line, or empty.")
    support_email: str = Field(..., description="The support email address, or empty.")
    support_phone_number: str = Field(..., description="The support phone number, or empty.")
    support_hours: str = Field(..., description="When support answers, or empty.")
    primary_contact: str = Field(..., description="The name of the platform's primary contact, or empty.")
    contact_url: str = Field(..., description="A page for contacting the organization.")
    copyright: str = Field(..., description="The copyright notice of the footer.")
    url_facebook: str = Field(..., description="The organization's Facebook page, or empty.")
    url_twitter: str = Field(..., description="The organization's X/Twitter page, or empty.")
    url_linkedin: str = Field(..., description="The organization's LinkedIn page, or empty.")
    url_slack: str = Field(..., description="An invitation to the project's Slack workspace, or empty.")
    logo_url: str = Field(..., description="The logo, an absolute url on the project's CDN.")
    marketing_site_url: str = Field(..., description="The organization's website.")
    project_website_url: str = Field(..., description="The Smarter project's website.")
    project_docs_url: str = Field(..., description="The documentation, docs.smarter.sh.")
    legal_url: str = Field(..., description="The legal page: terms, privacy and cookies.")
    environment_url: str = Field(..., description="This platform's own url, e.g. https://platform.example.com.")


class ConsoleSignIn(ConsoleSessionModel):
    """The ways to sign in or sign up that the sign-in pages offer."""

    google: bool = Field(..., description="Whether the Sign in with Google button shows.")
    github: bool = Field(..., description="Whether the Sign in with GitHub button shows.")
    sign_up: bool = Field(..., description="Whether anyone may create an account: the sign-up page answers 404 if not.")
    footer_links: bool = Field(..., description="Whether the sign-in page shows its footer's links.")
    doodle: bool = Field(..., description="Whether the sign-in pages show the doodle of the day.")


class ConsoleLanguageOption(ConsoleSessionModel):
    """A language that the console is translated into."""

    code: str = Field(..., description="Its code, e.g. pt-br.")
    name: str = Field(..., description="Its name, in itself, e.g. Português Brasileiro.")


class ConsoleLanguage(ConsoleSessionModel):
    """The console's languages, and the one that this response, and the session, are in."""

    current: str = Field(..., description="The code of the session's language.")
    bidi: bool = Field(..., description="Whether the session's language is written right to left.")
    languages: list[ConsoleLanguageOption] = Field(..., description="Every language the menu offers.")


class ConsoleCookies(ConsoleSessionModel):
    """The names and domain of Django's cookies, which the console's api calls send."""

    csrf_cookie_name: str = Field(..., description="The CSRF cookie, whose value is sent as X-CSRFToken.")
    session_cookie_name: str = Field(..., description="The session cookie.")
    cookie_domain: str = Field(..., description="The cookies' domain, or empty for the request's host.")


class ConsoleFlags(ConsoleSessionModel):
    """The console's optional features: which pages exist, and which tabs and widgets show."""

    connection: bool = Field(..., description="Whether the Connections pages exist.")
    customdomain: bool = Field(..., description="Whether the Custom Domains pages exist.")
    guardrail: bool = Field(..., description="Whether the Guardrails pages exist.")
    interview: bool = Field(default=False, description="Whether the Interviews pages exist.")
    catalog: bool = Field(default=False, description="Whether the Catalogs pages exist.")
    storage: bool = Field(default=False, description="Whether the Databases and FileStores pages exist.")
    llmclient: bool = Field(..., description="Whether the LLMClients pages exist.")
    llmhost: bool = Field(..., description="Whether the LLMHosts pages exist.")
    llmtool: bool = Field(..., description="Whether the LLMTools and Extensions pages exist.")
    mcpclient: bool = Field(..., description="Whether the MCPClients pages exist.")
    orchestrator: bool = Field(..., description="Whether the Orchestrators pages exist.")
    provider: bool = Field(..., description="Whether the Providers pages exist.")
    proxy: bool = Field(..., description="Whether the Proxies pages exist.")
    secret: bool = Field(..., description="Whether the Secrets pages exist.")
    vectorsearch: bool = Field(..., description="Whether the VectorSearches pages exist.")
    vectorstore: bool = Field(..., description="Whether the Vectorstores pages exist.")
    manifest_drop_zone: bool = Field(..., description="Whether the manifest drop zone page exists.")
    terminal: bool = Field(..., description="Whether the Terminal page exists for this user, a superuser.")
    passthrough: bool = Field(
        ..., description="Whether the Prompt Passthrough page exists: it is the Proxy app's, so it follows its flag."
    )
    server_logs: bool = Field(..., description="Whether the Server Logs tabs show.")
    did_you_know: bool = Field(..., description="Whether the header shows a Did you know? tip.")
    react_debug_mode: bool = Field(..., description="Whether the React apps log their debugging output.")


class ConsoleUser(ConsoleSessionModel):
    """The signed-in user."""

    username: str
    email: str
    first_name: str
    last_name: str
    is_superuser: bool
    is_staff: bool
    administers_account: bool = Field(
        ...,
        description=(
            "Whether the user administers the account that the console acts for: a superuser, staff, or an "
            "admin of that account only, e.g. a department's head."
        ),
    )
    profile_image_url: str = Field(..., description="The user's avatar, or the default image.")
    user_profile_count: int = Field(..., description="How many accounts the user belongs to.")


class ConsoleAccount(ConsoleSessionModel):
    """The account that the console acts for: that of the user's selected profile."""

    account_number: str = Field(..., description="The account's number, e.g. 3141-5926-5359.")
    name: str = Field(..., description="The account's company name.")


class ConsoleOnboarding(ConsoleSessionModel):
    """The state of the console's onboarding hints for the user."""

    enabled: bool = Field(..., description="Whether hints show by themselves.")
    seen: list[str] = Field(..., description="The hints that the user has seen, which no longer show by themselves.")


class ConsoleWelcome(ConsoleSessionModel):
    """The state of the welcome dialog for the user."""

    show_at_startup: bool = Field(
        ..., description="Whether the dialog's Show at startup box is ticked: it opens by itself at each sign-in."
    )
    show: bool = Field(
        ...,
        description=(
            "Whether it opens by itself now: the user hasn't closed it before, or its Show at startup box is "
            "ticked, and it hasn't been closed in this session."
        ),
    )


class ConsoleBadges(ConsoleSessionModel):
    """The counts that the sidebar shows beside its items."""

    extension_updates: int = Field(
        ..., description="Installed extensions with an update; 0 for a user who isn't a superuser."
    )


class ConsoleSidebar(ConsoleSessionModel):
    """
    The urls of the sidebar's links, reversed by the backend.

    A link that the platform or the user doesn't have is null, and the sidebar leaves it out.
    """

    dashboard: str = Field(..., description="The dashboard.")
    prompt_passthrough: Optional[str] = Field(..., description="The Prompt Passthrough, while it is enabled.")
    manifest_drop_zone: Optional[str] = Field(..., description="The manifest drop zone, while it is enabled.")
    terminal: Optional[str] = Field(..., description="The Terminal, for a superuser, while it is enabled.")
    providers: Optional[str] = Field(..., description="The Providers list, while providers are enabled.")
    proxies: Optional[str] = Field(..., description="The Proxies list, while proxies are enabled.")
    llmhost: Optional[str] = Field(..., description="The LLM Hosts list, while LLMHosts are enabled.")
    llmhostcompute: Optional[str] = Field(..., description="The LLM Host Compute list, while LLMHosts are enabled.")
    workbench: str = Field(..., description="The LLMClients list, the Prompt Engineer's Workbench.")
    orchestrators: Optional[str] = Field(..., description="The Orchestrators list, while orchestrators are enabled.")
    api_keys: str = Field(..., description="The API Keys list.")
    cli_activity: str = Field(..., description="The CLI Activity page: the cli's usage reports and history.")
    reports: str = Field(
        ..., description="The Reports page: the usage reports of every kind of resource, and the cli's, in one place."
    )
    custom_domains: Optional[str] = Field(..., description="The Custom Domains list, while Custom Domains are enabled.")
    extensions: Optional[str] = Field(..., description="The Extensions console, while LLMTools are enabled.")
    plugins: Optional[str] = Field(..., description="The LLM Tools list, while LLMTools are enabled.")
    approvals: Optional[str] = Field(
        default=None,
        description="The Approvals page, where an approver allows or denies a tool call, while LLMTools are enabled.",
    )
    mcpclients: Optional[str] = Field(..., description="The MCP Clients list, while MCPClients are enabled.")
    connections: Optional[str] = Field(..., description="The Connections list, while connections are enabled.")
    vectorsearches: Optional[str] = Field(..., description="The Vectorsearches list, while vectorsearches are enabled.")
    vectorstores: Optional[str] = Field(..., description="The Vectorstores list, while vectorstores are enabled.")
    budgets: str = Field(..., description="The Budgets list.")
    guardrails: Optional[str] = Field(..., description="The Guardrails list, while guardrails are enabled.")
    secrets: Optional[str] = Field(..., description="The Secrets list, while secrets are enabled.")
    interviews: Optional[str] = Field(default=None, description="The Interviews list, while Interviews are enabled.")
    catalogs: Optional[str] = Field(default=None, description="The Catalogs list, while Catalogs are enabled.")
    databases: Optional[str] = Field(default=None, description="The Databases list, while storage is enabled.")
    file_stores: Optional[str] = Field(default=None, description="The FileStores list, while storage is enabled.")
    app_builder: Optional[str] = Field(
        default=None, description="Smarter App Builder, while the platform has it enabled."
    )
    example_manifests: str = Field(..., description="The example manifests.")
    openapi: str = Field(..., description="The OpenAPI contract.")
    json_schemas: str = Field(..., description="The SAM JSON Schemas.")
    infrastructure_resources: Optional[str] = Field(
        ..., description="The Infrastructure Resources list, for a superuser."
    )
    account: Optional[str] = Field(..., description="The Account page, for a staff user or a superuser.")
    users: Optional[str] = Field(..., description="The Users page, for a staff user or a superuser.")
    admin: Optional[str] = Field(..., description="The Django admin, for a staff user.")


class ConsoleSession(ConsoleSessionModel):
    """Everything that the console needs to start, for the request's user, or for a visitor who isn't signed in."""

    is_authenticated: bool = Field(..., description="Whether the request has a signed-in user.")
    version: str = Field(..., description="The platform's version.")
    branding: ConsoleBranding
    sign_in: ConsoleSignIn
    language: ConsoleLanguage
    cookies: ConsoleCookies
    flags: ConsoleFlags
    sam_kinds: list[str] = Field(
        ...,
        description=(
            "Every SAM kind, sorted by name, e.g. LLMClient: the docs pages list each one's example manifest "
            "and JSON Schema."
        ),
    )
    user: Optional[ConsoleUser] = Field(..., description="The signed-in user, or null.")
    account: Optional[ConsoleAccount] = Field(..., description="The account the console acts for, or null.")
    onboarding: Optional[ConsoleOnboarding] = Field(..., description="The onboarding hints' state, or null.")
    welcome: Optional[ConsoleWelcome] = Field(..., description="The welcome dialog's state, or null.")
    badges: Optional[ConsoleBadges] = Field(..., description="The sidebar's counts, or null.")
    sidebar: Optional[ConsoleSidebar] = Field(..., description="The sidebar's links, or null.")


RESPONSE_MODELS: tuple[type[BaseModel], ...] = (ConsoleSession,)
"""What the view sends."""


def contract_schema() -> SmarterDictType:
    """
    Return the contract's JSON Schema (draft 2020-12): one definition, in ``$defs``, per model.

    It also has the models of the console's account api, :mod:`smarter.apps.core.account.api.web.contract`, so that the
    console generates every type it sends and receives from one schema.

    :returns: The schema.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.core.account.api.web import contract as account_contract

    models: list[tuple[type[BaseModel], JsonSchemaMode]] = []
    for model in RESPONSE_MODELS + account_contract.RESPONSE_MODELS:
        models.append((model, "serialization"))
    for model in account_contract.REQUEST_MODELS:
        models.append((model, "validation"))
    _, schema = models_json_schema(
        models,
        title="Smarter web console session contract",
        description=(
            "What the web console needs to start, from GET /api/web/session/: the user, the account, the "
            "platform's branding, its sign-in options, features and languages, and the state of the welcome "
            "dialog and onboarding hints; and the requests and responses of its account api, /api/web/account/. "
            "Generated from smarter.apps.backoffice.console.session.contract and smarter.apps.core.account.api.web.contract; "
            "do not edit."
        ),
    )
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": SCHEMA_ID, **schema}


def contract_schema_json() -> str:
    """
    Return the contract's JSON Schema, as the text of ``console-session.schema.json``.

    :returns: The schema, as indented JSON with sorted keys and a final newline.
    """
    return json.dumps(contract_schema(), indent=2, sort_keys=True) + "\n"


__all__ = [
    "ConsoleAccount",
    "ConsoleBadges",
    "ConsoleBranding",
    "ConsoleCookies",
    "ConsoleFlags",
    "ConsoleLanguage",
    "ConsoleLanguageOption",
    "ConsoleOnboarding",
    "ConsoleSession",
    "ConsoleSessionModel",
    "ConsoleSidebar",
    "ConsoleSignIn",
    "ConsoleUser",
    "ConsoleWelcome",
    "RESPONSE_MODELS",
    "SCHEMA_ID",
    "SCHEMA_PATH",
    "contract_schema",
    "contract_schema_json",
]
