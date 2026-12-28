# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Configure how the platform calls LLMs and tools, and the features that are based on them.

The settings limit cost and duration, and provide defaults for manifests that don't specify a value. They fall into
these groups:

- **Prompts**: the limits on tool calls, on the length of a conversation, and on the calls between LLMClients, e.g.
  :attr:`~LLMSettings.max_tool_rounds` and :attr:`~LLMSettings.llm_max_context_tokens`.
- **Defaults of the LLM**, ``llm_default_*``: the Provider, the model, the system prompt, the temperature and the length
  of an answer.
- **Tools**, ``app_llmtool_*``: Plugins, and the registry of Extensions.
- **App Builder**, ``app_appbuilder_*``: its LLM, and the template of its projects.
- **MCPServer**, ``app_mcpserver_*``: rate limits, and the networks with access to the operations endpoint.
- **Retention**: the number of days after which the prompt history and inactive projects are deleted.

The api keys of LLM providers aren't settings. They are Secrets, to which the Providers refer. See
``bootstrap_secrets_dir`` in :mod:`smarter.common.conf.settings.platform`.
"""

from typing import Optional, Union

from pydantic import BaseModel, Field, ValidationInfo

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import (
    before_field_validator,
    comma_separated,
    field_default,
    parse_int_setting,
)
from smarter.common.exceptions import SmarterConfigurationError
from smarter.common.utils.networks import normalized_networks


class LLMSettings(BaseModel):
    """
    Declare the limits and defaults of prompts, tools, App Builder and the MCPServer.

    A value in the manifest of an LLMClient or Plugin takes precedence over a default here.
    """

    max_tool_rounds: int = Field(
        5,
        ge=1,
        description="The most requests of one prompt that offer the LLM its tools.",
        title="Max Tool Rounds",
    )
    """
    The maximum number of requests per prompt that offer tools to the LLM.

    An LLM may need several rounds of tool calls, e.g. if the arguments of a call depend on the result of the previous
    one. Each round can contain several tool calls. After the last round, the LLM receives the results without tools,
    and must answer. See :meth:`smarter.apps.backoffice.harness.harness.SmarterHarness.harness`.

    Environment variable: ``SMARTER_MAX_TOOL_ROUNDS``

    :type: int
    :default: 5
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("max_tool_rounds")
    def parse_max_tool_rounds(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`max_tool_rounds` to an integer of at least 1.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting("max_tool_rounds", v, field_default(cls, "max_tool_rounds"), minimum=1)

    agent_max_depth: int = Field(
        2,
        ge=0,
        description=(
            "The most LLMClients that one chat's prompt may pass a question through, one asking the next. 0: no "
            "LLMClient asks another."
        ),
        title="Agent Max Depth",
    )
    """
    The maximum depth of the chain in which LLMClients call each other as tools, or 0 to disable these calls.

    An LLMClient can call the LLMClients in ``spec.config.agents`` of its manifest, and these can call their own. Each
    level adds latency and cost to the prompt. With a depth of 2, the LLMClient of a chat can call a second one, which
    can call a third. See :mod:`smarter.apps.backoffice.llmtool.agents`.

    Environment variable: ``SMARTER_AGENT_MAX_DEPTH``

    :type: int
    :default: 2
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    @before_field_validator("agent_max_depth")
    def parse_agent_max_depth(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`agent_max_depth` to an integer of at least 0.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting("agent_max_depth", v, field_default(cls, "agent_max_depth"), minimum=0)

    llm_max_context_tokens: int = Field(
        32_000,
        ge=2_000,
        description=(
            "The most tokens of a conversation that one request sends the LLM, unless an LLMClient's manifest sets "
            "its own. A longer conversation is compacted."
        ),
        title="LLM Max Context Tokens",
    )
    """
    The maximum number of tokens of a conversation that a request sends to the LLM.

    If a conversation exceeds the threshold, 80% of this number by default, the harness compacts it: it removes the
    results of old tool calls, and replaces the older turns with a summary, which the LLM writes. An LLMClient can
    override both values with ``spec.config.compaction.maxContextTokens`` and ``spec.config.compaction.threshold``. The
    number is limited to the context window of the model. See :mod:`smarter.apps.backoffice.harness.base.compaction`.

    Environment variable: ``SMARTER_LLM_MAX_CONTEXT_TOKENS``

    :type: int
    :default: 32000
    :raises SmarterConfigurationError: If the value is not an integer of at least 2000.
    """

    @before_field_validator("llm_max_context_tokens")
    def parse_llm_max_context_tokens(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`llm_max_context_tokens` to an integer of at least 2000.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer of at least 2000.
        """
        return parse_int_setting(
            "llm_max_context_tokens", v, field_default(cls, "llm_max_context_tokens"), minimum=2_000
        )

    llm_default_context_window: int = Field(
        128_000,
        ge=2_000,
        description=(
            "The context window, in tokens, of a model whose window Smarter doesn't know: one that its Provider's "
            "model listing doesn't report, and that hasn't rejected a request for its length."
        ),
        title="LLM Default Context Window",
    )
    """
    The context window, in tokens, of a model whose context window is unknown.

    The context window is the maximum number of tokens in a request and its answer. The platform determines it from the
    Provider's list of models (``ProviderModel.context_window``), or from the error of the first request that exceeds
    it. A request that exceeds the context window is compacted and sent again.

    Environment variable: ``SMARTER_LLM_DEFAULT_CONTEXT_WINDOW``

    :type: int
    :default: 128000
    :raises SmarterConfigurationError: If the value is not an integer of at least 2000.
    """

    @before_field_validator("llm_default_context_window")
    def parse_llm_default_context_window(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`llm_default_context_window` to an integer of at least 2000.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not an integer of at least 2000.
        """
        return parse_int_setting(
            "llm_default_context_window", v, field_default(cls, "llm_default_context_window"), minimum=2_000
        )

    prompt_history_max_age: int = Field(
        90,
        ge=1,
        description="Days to keep chat sessions and their prompt history before they are deleted.",
        title="Prompt History Max Age",
    )
    """
    The number of days to keep the history of prompts.

    :func:`~smarter.apps.backoffice.prompt.tasks.history.purge_prompt_history` runs once a day. It deletes the messages
    of a :class:`~smarter.apps.backoffice.prompt.models.Prompt` if the latest one is older than this, and the
    :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` and
    :class:`~smarter.apps.backoffice.prompt.models.PromptPluginUsage` rows that are older than this. It then deletes the
    Prompts that are older than this and have no remaining rows.

    Environment variable: ``SMARTER_PROMPT_HISTORY_MAX_AGE``

    :type: int
    :default: 90
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("prompt_history_max_age")
    def parse_prompt_history_max_age(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`prompt_history_max_age` to an integer of at least 1.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting("prompt_history_max_age", v, field_default(cls, "prompt_history_max_age"), minimum=1)

    app_appbuilder_project_max_age: int = Field(
        0,
        ge=0,
        description="Days to keep an idle App Builder project before it is deleted, or 0 to keep every project.",
        title="App Builder Project Max Age",
    )
    """
    The number of days to keep an inactive App Builder project, or 0 to keep all projects.

    :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.purge_app_projects` runs once a day, and deletes each
    :class:`~smarter.apps.frontoffice.appbuilder.models.AppProject` that has been inactive for longer than this,
    including its conversation and design.

    Environment variable: ``SMARTER_APP_APPBUILDER_PROJECT_MAX_AGE``

    :type: int
    :default: 0
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    @before_field_validator("app_appbuilder_project_max_age")
    def parse_app_appbuilder_project_max_age(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`app_appbuilder_project_max_age` to an integer of at least 0.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting(
            "app_appbuilder_project_max_age", v, field_default(cls, "app_appbuilder_project_max_age"), minimum=0
        )

    app_appbuilder_provider: str = Field(
        "openai",
        description="The LLM provider of Smarter App Builder.",
        examples=["openai", "anthropic"],
        title="App Builder LLM Provider",
    )
    """
    The name of the Provider of App Builder's LLM.

    ``manage.py initialize_app_builder`` writes it to App Builder's LLMClient, with :attr:`app_appbuilder_model`.

    Environment variable: ``SMARTER_APP_APPBUILDER_PROVIDER``

    :type: str
    :default: ``"openai"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    app_appbuilder_model: str = Field(
        "gpt-6-luna",
        description="The LLM model of Smarter App Builder, one of its provider's.",
        examples=["gpt-6-luna"],
        title="App Builder LLM Model",
    )
    """
    The model of App Builder's LLM, from :attr:`app_appbuilder_provider`.

    The LLM interviews users, and writes the design and the manifests of their apps. A more capable model improves the
    results, at a higher cost.

    Environment variable: ``SMARTER_APP_APPBUILDER_MODEL``

    :type: str
    :default: ``"gpt-6-luna"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    app_appbuilder_template: str = Field(
        "https://github.com/smarter-sh/smarter-cookiecutter",
        description="The Cookiecutter template of the App Builder projects' repositories, as a git url.",
        examples=["https://github.com/smarter-sh/smarter-cookiecutter"],
        title="App Builder Repository Template",
    )
    """
    The git url of the Cookiecutter template from which App Builder creates the repositories of its projects.

    A worker executes the hooks of the template, which are Python code, so the repository must be trusted.

    Environment variable: ``SMARTER_APP_APPBUILDER_TEMPLATE``

    :type: str
    :default: ``"https://github.com/smarter-sh/smarter-cookiecutter"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    app_appbuilder_template_version: str = Field(
        "v1.2.0",
        description="The release of the template of the App Builder projects' repositories, as a git tag or commit.",
        examples=["v1.2.0"],
        title="App Builder Repository Template Version",
    )
    """
    The version of :attr:`app_appbuilder_template`, as a git tag or the SHA of a commit.

    Environment variable: ``SMARTER_APP_APPBUILDER_TEMPLATE_VERSION``

    :type: str
    :default: ``"v1.2.0"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    @before_field_validator(
        "app_appbuilder_provider",
        "app_appbuilder_model",
        "app_appbuilder_template",
        "app_appbuilder_template_version",
    )
    def validate_app_appbuilder_llm(cls, v: Optional[str], info: ValidationInfo) -> str:
        """
        Replace an empty Provider, model or template of App Builder with the default.

        :param v: The value.
        :param info: The validation context, which contains the name of the field.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-empty string.
        """
        name = str(info.field_name)
        if v in THE_EMPTY_SET:
            return str(field_default(cls, name))
        if not isinstance(v, str) or not v.strip():
            raise SmarterConfigurationError(f"{name} of type {type(v)} is not a non-empty str: {v}")
        return v.strip()

    app_llmtool_plugin_max_data_results: int = Field(
        50,
        gt=0,
        description="A global maximum number of data row results that can be returned by any Smarter plugin.",
        title="Plugin Max Data Results",
    )
    """
    The maximum number of rows that a Plugin returns to the LLM.

    The rows are part of the next request to the LLM, so a large result increases its cost, and can exceed the context
    window of the model.

    Environment variable: ``SMARTER_APP_LLMTOOL_PLUGIN_MAX_DATA_RESULTS``

    :type: int
    :default: 50
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("app_llmtool_plugin_max_data_results")
    def parse_app_llmtool_plugin_max_data_results(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`app_llmtool_plugin_max_data_results` to an integer.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting(
            "app_llmtool_plugin_max_data_results",
            v,
            field_default(cls, "app_llmtool_plugin_max_data_results"),
            minimum=0,
        )

    app_llmtool_extension_registry_url: str = Field(
        "https://smarter-sh.github.io/extensions-registry/index.json",
        description="The url of the Smarter Extension registry's signed index, index.json.",
        examples=["https://smarter-sh.github.io/extensions-registry/index.json"],
        title="Extension Registry URL",
    )
    """
    The url of the index of the Smarter Extension registry.

    The index lists the Extensions that administrators can install from the Django admin, their versions, and the trust
    badges of their publishers. The platform checks it daily for new versions of the installed Extensions. The signature
    of the index has the same url with the suffix ``.sig``, and is verified with
    :attr:`app_llmtool_extension_registry_public_key`.

    Environment variable: ``SMARTER_APP_LLMTOOL_EXTENSION_REGISTRY_URL``

    :type: str
    :default: ``"https://smarter-sh.github.io/extensions-registry/index.json"``
    :raises SmarterConfigurationError: If the value isn't an https url.
    """

    @before_field_validator("app_llmtool_extension_registry_url")
    def validate_app_llmtool_extension_registry_url(cls, v: Optional[str]) -> str:
        """
        Verify that :attr:`app_llmtool_extension_registry_url` is an https url.

        :param v: The value.
        :returns: The url, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value isn't an https url.
        """
        if v is None or str(v).strip() == "":
            return field_default(cls, "app_llmtool_extension_registry_url")
        v = str(v).strip()
        if not v.startswith("https://"):
            raise SmarterConfigurationError(f"extension_registry_url {v} must be an https url.")
        return v

    app_llmtool_extension_registry_public_key: str = Field(
        "",
        description="The base64 Ed25519 public key that verifies the extension registry's index. Empty disables the registry.",
        title="Extension Registry Public Key",
    )
    """
    The base64-encoded Ed25519 public key that verifies the signature of the Extension registry's index.

    If it is empty, the registry is disabled: administrators can install Extensions only from uploaded archives, and the
    platform doesn't check for new versions.

    Environment variable: ``SMARTER_APP_LLMTOOL_EXTENSION_REGISTRY_PUBLIC_KEY``

    :type: str
    :default: An empty string
    """

    app_mcpserver_rate_limit: int = Field(
        1200,
        ge=0,
        description="The maximum number of requests per minute that one client IP address may send to the MCPServer's endpoints without a credential. 0 disables the limit.",
        title="MCP Server Rate Limit",
    )
    """
    The maximum number of unauthenticated requests per minute from an IP address to the MCPServer, or 0 for no limit.

    The public tools of :mod:`smarter.apps.backoffice.mcpserver` require no authentication, so the limit protects the
    database from excessive requests. The MCPServer answers further requests with ``429 Too Many Requests`` until the
    minute ends. Authenticated requests are subject to :attr:`app_mcpserver_rate_limit_key`, and requests from an
    unknown address to :attr:`app_mcpserver_rate_limit_unknown`.

    Environment variable: ``SMARTER_APP_MCPSERVER_RATE_LIMIT``

    :type: int
    :default: 1200
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_rate_limit_key: int = Field(
        1200,
        ge=0,
        description="The maximum number of requests per minute to the MCPServer's endpoints for one api key, or one user of the platform's own MCPClients. 0 disables the limit.",
        title="MCP Server Rate Limit per Key",
    )
    """
    The maximum number of requests per minute to the MCPServer for each api key or user, or 0 for no limit.

    It applies to each api key of the staff-only endpoint, and to each user on whose behalf an MCPClient of the platform
    sends signed requests. The requests that the platform sends on its own behalf, e.g. to refresh the catalogs of
    MCPClients, are counted together.

    Environment variable: ``SMARTER_APP_MCPSERVER_RATE_LIMIT_KEY``

    :type: int
    :default: 1200
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_rate_limit_unknown: int = Field(
        300,
        ge=0,
        description="The maximum number of requests per minute that all clients whose address is unknown may send to the MCPServer's endpoints together. 0 disables the limit.",
        title="MCP Server Rate Limit for Unknown Addresses",
    )
    """
    The maximum number of requests per minute to the MCPServer from all unknown addresses combined, or 0 for no limit.

    The address of an unauthenticated request is unknown if, for example, the request reaches the platform without the
    headers of its proxies.

    Environment variable: ``SMARTER_APP_MCPSERVER_RATE_LIMIT_UNKNOWN``

    :type: int
    :default: 300
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_rate_limit_tool_calls: int = Field(
        120,
        ge=0,
        description="The maximum number of tools/call messages per minute to the MCPServer's endpoints, for each address, key or user. 0 disables the limit.",
        title="MCP Server Tool Call Rate Limit",
    )
    """
    The maximum number of ``tools/call`` messages per minute to the MCPServer, or 0 for no limit.

    It applies to each address, api key and user, and to all unknown addresses combined, in addition to the limits on
    requests, because a tool call is more expensive than ``tools/list`` or ``ping``. Each call in a batch is counted.

    Environment variable: ``SMARTER_APP_MCPSERVER_RATE_LIMIT_TOOL_CALLS``

    :type: int
    :default: 120
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_operations_allowed_cidrs: list[str] = Field(
        [],
        description="The networks, as CIDR ranges separated by commas, from which an api key may call the MCPServer's staff-only operations endpoint. Empty for anywhere.",
        examples=[["203.0.113.0/24", "2001:db8::/32"]],
        title="MCP Server Operations Allowed Networks",
    )
    """
    The networks from which api keys can access the MCPServer's operations endpoint, as CIDR ranges separated by commas.

    The endpoint, ``/api/v1/mcp/smarter-operations/``, is restricted to staff, and provides access to the platform's
    logs. This setting can restrict it further, e.g. to a VPN. The MCPServer answers a request from any other address
    with ``403 Forbidden``, before it validates the api key. The address is the one that the platform's proxies report.
    The restriction doesn't apply to the signed requests of the platform's own MCPClients.

    An api key can have its own :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks`.

    Environment variable: ``SMARTER_APP_MCPSERVER_OPERATIONS_ALLOWED_CIDRS``

    :type: list[str]
    :default: An empty list, which permits all addresses
    :raises SmarterConfigurationError: If the value isn't a list of CIDR ranges or addresses.
    """

    @before_field_validator("app_mcpserver_operations_allowed_cidrs")
    def parse_app_mcpserver_operations_allowed_cidrs(cls, v: Optional[Union[str, list[str]]]) -> list[str]:
        """
        Split :attr:`app_mcpserver_operations_allowed_cidrs`, and verify each network.

        :param v: A list, or a comma-separated string.
        :returns: The networks, in canonical form.
        :raises SmarterConfigurationError: If the value isn't a list of CIDR ranges or addresses.
        """
        if v in THE_EMPTY_SET:
            return []
        values = comma_separated(v)
        if not isinstance(values, list):
            raise SmarterConfigurationError(f"app_mcpserver_operations_allowed_cidrs is not a list: {type(values)}")
        try:
            networks = normalized_networks(values)
        except ValueError as e:
            raise SmarterConfigurationError(f"app_mcpserver_operations_allowed_cidrs: {e}") from e
        return networks

    @before_field_validator("app_mcpserver_rate_limit")
    def parse_app_mcpserver_rate_limit(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`app_mcpserver_rate_limit` to an integer of at least 0.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit", v, field_default(cls, "app_mcpserver_rate_limit"), minimum=0
        )

    @before_field_validator("app_mcpserver_rate_limit_key")
    def parse_app_mcpserver_rate_limit_key(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`app_mcpserver_rate_limit_key` to an integer of at least 0.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit_key", v, field_default(cls, "app_mcpserver_rate_limit_key"), minimum=0
        )

    @before_field_validator("app_mcpserver_rate_limit_unknown")
    def parse_app_mcpserver_rate_limit_unknown(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`app_mcpserver_rate_limit_unknown` to an integer of at least 0.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit_unknown", v, field_default(cls, "app_mcpserver_rate_limit_unknown"), minimum=0
        )

    @before_field_validator("app_mcpserver_rate_limit_tool_calls")
    def parse_app_mcpserver_rate_limit_tool_calls(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`app_mcpserver_rate_limit_tool_calls` to an integer of at least 0.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-negative integer.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit_tool_calls",
            v,
            field_default(cls, "app_mcpserver_rate_limit_tool_calls"),
            minimum=0,
        )

    llm_default_provider: str = Field(
        "openai",
        description="The default LLM provider to use for language model interactions.",
        examples=["openai", "anthropic", "gemini", "llama"],
        title="Default LLM Provider",
    )
    """
    The name of the Provider that is used if none is specified, e.g. ``openai``.

    A Provider of this name must exist. ``manage.py initialize_providers`` creates the built-in ones.

    Environment variable: ``SMARTER_LLM_DEFAULT_PROVIDER``

    :type: str
    :default: ``"openai"``
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("llm_default_provider")
    def validate_llm_default_provider(cls, v: Optional[str]) -> Optional[str]:
        """
        Replace an empty :attr:`llm_default_provider` with the default.

        :param v: The value.
        :returns: The name, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "llm_default_provider") is not None:
            return field_default(cls, "llm_default_provider")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"llm_default_provider of type {type(v)} is not a str: {v}")
        return v

    llm_default_model: str = Field(
        "gpt-6-luna",
        description="The default model of the default LLM provider, for plugins whose manifests don't name one.",
        examples=["gpt-6-luna"],
        title="Default LLM Model",
    )
    """
    The model of :attr:`llm_default_provider` for Plugins whose manifest doesn't specify one.

    Environment variable: ``SMARTER_LLM_DEFAULT_MODEL``

    :type: str
    :default: ``"gpt-6-luna"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    @before_field_validator("llm_default_model")
    def validate_llm_default_model(cls, v: Optional[str]) -> str:
        """
        Replace an empty :attr:`llm_default_model` with the default, and remove whitespace.

        :param v: The value.
        :returns: The name of the model, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a non-empty string.
        """
        if v in THE_EMPTY_SET:
            return str(field_default(cls, "llm_default_model"))
        if not isinstance(v, str) or not v.strip():
            raise SmarterConfigurationError(f"llm_default_model of type {type(v)} is not a non-empty str: {v}")
        return v.strip()

    llm_default_system_role: str = Field(
        (
            "You are a helpful llmclient. When given the opportunity to utilize "
            "function calling, you should always do so. This will allow you to "
            "provide the best possible responses to the user. If you are unable to "
            "provide a response, you should prompt the user for more information. If "
            "you are still unable to provide a response, you should inform the user "
            "that you are unable to help them at this time."
        ),
        description="The default system role prompt to use for language model interactions.",
        examples=["You are a helpful llmclient..."],
        title="Default LLM System Role",
    )
    """
    The default system prompt, which determines the LLM's behavior in a conversation.

    Environment variable: ``SMARTER_LLM_DEFAULT_SYSTEM_ROLE``

    :type: str
    :default: A prompt that instructs the LLM to call its tools
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("llm_default_system_role")
    def validate_llm_default_system_role(cls, v: Optional[str]) -> Optional[str]:
        """
        Replace an empty :attr:`llm_default_system_role` with the default.

        :param v: The value.
        :returns: The system prompt, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a string.
        """
        if str(v) in THE_EMPTY_SET and field_default(cls, "llm_default_system_role") is not None:
            return field_default(cls, "llm_default_system_role")

        if not isinstance(v, str):
            raise SmarterConfigurationError(f"llm_default_system_role of type {type(v)} is not a str: {v}")
        return v

    llm_default_temperature: float = Field(
        1.0,
        description="The default temperature to use for language model interactions.",
        examples=[0.0, 0.5, 1.0],
        title="Default LLM Temperature",
    )
    """
    The default sampling temperature.

    A low temperature makes the answers of an LLM more deterministic, and a high temperature makes them more varied.

    Environment variable: ``SMARTER_LLM_DEFAULT_TEMPERATURE``

    :type: float
    :default: 1.0
    :raises SmarterConfigurationError: If the value is not a number.
    """

    @before_field_validator("llm_default_temperature")
    def validate_openai_default_temperature(cls, v: Optional[float]) -> float:
        """
        Convert :attr:`llm_default_temperature` to a float.

        :param v: The value.
        :returns: The temperature, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a number.
        """
        if isinstance(v, float):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "llm_default_temperature")
        try:
            retval = float(v)  # type: ignore
            return retval
        except (TypeError, ValueError) as e:
            raise SmarterConfigurationError(f"llm_default_temperature of type {type(v)} is not a float: {v}") from e

    llm_default_max_tokens: int = Field(
        2048,
        ge=1,
        description="The default maximum number of tokens to generate for language model interactions.",
        examples=[256, 512, 1024, 2048],
        title="Default LLM Max Tokens",
    )
    """
    The maximum number of tokens in an answer of the LLM, if the manifest doesn't specify one.

    A longer answer is cut off. For English text, a token corresponds to about four characters.

    Environment variable: ``SMARTER_LLM_DEFAULT_MAX_TOKENS``

    :type: int
    :default: 2048
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("llm_default_max_tokens")
    def validate_openai_default_max_completion_tokens(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`llm_default_max_tokens` to an integer.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting("llm_default_max_tokens", v, field_default(cls, "llm_default_max_tokens"))

    prompt_threads: int = Field(
        32,
        ge=1,
        description="The threads in each web server process that run streamed chat prompts.",
        title="Prompt Threads",
    )
    """
    The maximum number of threads in each web server process that run streamed prompts.

    A prompt occupies a thread until it is complete, and mostly waits for the LLM and its tools. Further prompts are
    queued. The thread pool is separate from the default executor of the event loop, which Django and asyncio use. See
    :func:`smarter.apps.backoffice.prompt.progress.executor.prompt_executor`.

    Environment variable: ``SMARTER_PROMPT_THREADS``

    :type: int
    :default: 32
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("prompt_threads")
    def parse_prompt_threads(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert :attr:`prompt_threads` to an integer, and verify that it is positive.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is not a positive integer.
        """
        return parse_int_setting("prompt_threads", v, field_default(cls, "prompt_threads"))


__all__ = ["LLMSettings"]
