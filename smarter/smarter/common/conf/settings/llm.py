# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""The settings of LLM requests, prompts, tools, plugins, extensions and the MCP server."""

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
    """LLM defaults, prompts, tools, plugins, extensions and the MCP server."""

    max_tool_rounds: int = Field(
        5,
        ge=1,
        description="The most requests of one prompt that offer the LLM its tools.",
        title="Max Tool Rounds",
    )
    """
    The most requests of one prompt that offer the LLM its tools.

    An LLM often needs more than one round of tool calls, e.g. a forecast, and then an image
    search with the forecast's place, or a chain of MCP tool calls, each using the last one's
    result. One round can hold several tool calls. After this many requests with tools, the LLM
    is sent the tool results without tools, so that it answers with what it has.

    :type: int
    :default: 5
    :raises SmarterConfigurationError: If the value is not a positive integer.

    see: :meth:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.SmarterHarness.harness`
    """

    @before_field_validator("max_tool_rounds")
    def parse_max_tool_rounds(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'max_tool_rounds' field.

        Args:
            v (Optional[Union[int, str]]): the max_tool_rounds value to validate
        Returns:
            int: The validated max_tool_rounds.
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
    The most LLMClients that one chat's prompt may pass a question through, one asking the next: ``SMARTER_AGENT_MAX_DEPTH``.

    An LLMClient whose manifest has ``spec.config.agents`` may ask the LLMClients that it lists, each as a tool (see
    :mod:`smarter.apps.backoffice.llmtool.agents`). Each LLMClient that it asks may ask its own, and every step adds
    an LLM's answer to the time and the cost of the chat's prompt. No manifest's author sees the whole chain, so the
    operator caps it here. With the default, 2, a chat's LLMClient may ask another, which may ask a third, which asks
    nobody. 0 turns the feature off.

    :type: int
    :default: 2
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    @before_field_validator("agent_max_depth")
    def parse_agent_max_depth(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'agent_max_depth' field.

        Args:
            v (Optional[Union[int, str]]): the agent_max_depth value to validate
        Returns:
            int: The validated agent_max_depth.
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
    The most tokens of a conversation that one request sends the LLM: ``SMARTER_LLM_MAX_CONTEXT_TOKENS``.

    Every request sends the whole conversation again, so each prompt of a long chat costs more than the one before.
    When a request would pass 80% of this budget (an LLMClient's ``spec.config.compaction.threshold``), the harness
    compacts the conversation: it clears the results of old tool calls, then has the LLM summarize the older turns,
    and sends the summary in their place (see
    :mod:`smarter.apps.backoffice.provider.services.text_completion.lib.harness.base.compaction`). A model whose
    context window is smaller gets its window instead. An LLMClient's ``spec.config.compaction.maxContextTokens``
    replaces this budget, up to the model's window. The default, 32,000, sends about as much as the 100,000
    characters to which Smarter once cut a conversation.

    :type: int
    :default: 32000
    :raises SmarterConfigurationError: If the value is not an integer of at least 2000.
    """

    @before_field_validator("llm_max_context_tokens")
    def parse_llm_max_context_tokens(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'llm_max_context_tokens' field.

        Args:
            v (Optional[Union[int, str]]): the llm_max_context_tokens value to validate
        Returns:
            int: The validated llm_max_context_tokens.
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
    The context window of a model whose window Smarter doesn't know: ``SMARTER_LLM_DEFAULT_CONTEXT_WINDOW``.

    A model's window is the most tokens that one request and its answer may hold together. Smarter reads it from the
    Provider's model listing, when the vendor reports it (``ProviderModel.context_window``), and learns it from the
    first request that the model rejects as too long. Until then, this is the window that the harness assumes. A
    request that is too long anyway is compacted and sent again.

    :type: int
    :default: 128000
    :raises SmarterConfigurationError: If the value is not an integer of at least 2000.
    """

    @before_field_validator("llm_default_context_window")
    def parse_llm_default_context_window(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'llm_default_context_window' field.

        Args:
            v (Optional[Union[int, str]]): the llm_default_context_window value to validate
        Returns:
            int: The validated llm_default_context_window.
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
    Days to keep chat sessions and their prompt history before they are deleted.

    A chat session (a :class:`~smarter.apps.backoffice.prompt.models.Prompt`) saves each message of its thread
    as a :class:`~smarter.apps.backoffice.prompt.models.PromptMessage` row, plus a
    :class:`~smarter.apps.backoffice.prompt.models.PromptToolCall` or
    :class:`~smarter.apps.backoffice.prompt.models.PromptPluginUsage` row for each tool or plugin it used.
    Celery Beat runs :func:`~smarter.apps.backoffice.prompt.tasks.history.purge_prompt_history` once a day, which
    deletes a session's thread once its newest message is older than this, the other rows when they are older
    than this, then the sessions that are older than this and have none left. A session that is still in use
    keeps its thread and its recent rows.

    Set it with ``SMARTER_PROMPT_HISTORY_MAX_AGE``.

    :type: int
    :default: 90
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("prompt_history_max_age")
    def parse_prompt_history_max_age(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'prompt_history_max_age' field.

        Args:
            v (Optional[Union[int, str]]): the prompt_history_max_age value to validate
        Returns:
            int: The validated prompt_history_max_age.
        """
        return parse_int_setting("prompt_history_max_age", v, field_default(cls, "prompt_history_max_age"), minimum=1)

    app_appbuilder_project_max_age: int = Field(
        0,
        ge=0,
        description="Days to keep an idle App Builder project before it is deleted, or 0 to keep every project.",
        title="App Builder Project Max Age",
    )
    """
    Days to keep an idle App Builder project before it is deleted, or 0 to keep every project.

    A project (an :class:`~smarter.apps.frontoffice.appbuilder.models.AppProject`) holds its whole conversation,
    which :attr:`prompt_history_max_age` doesn't apply to, and its design. Celery Beat runs
    :func:`~smarter.apps.frontoffice.appbuilder.tasks.projects.purge_app_projects` once a day, which deletes the
    projects that nobody has worked on for longer than this.

    Set it with ``SMARTER_APP_APPBUILDER_PROJECT_MAX_AGE``.

    :type: int
    :default: 0
    :raises SmarterConfigurationError: If the value is not zero or a positive integer.
    """

    @before_field_validator("app_appbuilder_project_max_age")
    def parse_app_appbuilder_project_max_age(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'app_appbuilder_project_max_age' field.

        Args:
            v (Optional[Union[int, str]]): the app_appbuilder_project_max_age value to validate
        Returns:
            int: The validated app_appbuilder_project_max_age.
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
    The LLM provider of Smarter App Builder, the name of one of the platform's Providers.

    ``manage.py initialize_app_builder`` writes it, with :attr:`app_appbuilder_model`, into App Builder's LLMClient.
    Set it with ``SMARTER_APP_APPBUILDER_PROVIDER``.

    :type: str
    :default: ``"openai"``
    """

    app_appbuilder_model: str = Field(
        "gpt-6-luna",
        description="The LLM model of Smarter App Builder, one of its provider's.",
        examples=["gpt-6-luna"],
        title="App Builder LLM Model",
    )
    """
    The LLM model of Smarter App Builder, one of :attr:`app_appbuilder_provider`'s.

    App Builder interviews people and writes their app's design and manifests, so a more capable model gives better
    apps, and costs the people who use it more. Set it with ``SMARTER_APP_APPBUILDER_MODEL``.

    :type: str
    :default: ``"gpt-6-luna"``
    """

    app_appbuilder_template: str = Field(
        "https://github.com/smarter-sh/smarter-cookiecutter",
        description="The Cookiecutter template of the App Builder projects' repositories, as a git url.",
        examples=["https://github.com/smarter-sh/smarter-cookiecutter"],
        title="App Builder Repository Template",
    )
    """
    The Cookiecutter template of the App Builder projects' repositories, as a git url.

    A worker runs the template's hooks, which are Python code, so name only a repository that you control or trust. App
    Builder works from the ``CLAUDE.md`` and the skills that it generates. Set it with ``SMARTER_APP_APPBUILDER_TEMPLATE``.

    :type: str
    :default: ``"https://github.com/smarter-sh/smarter-cookiecutter"``
    """

    app_appbuilder_template_version: str = Field(
        "v1.0.0",
        description="The release of the template of the App Builder projects' repositories, as a git tag or commit.",
        examples=["v1.0.0"],
        title="App Builder Repository Template Version",
    )
    """
    The release of :attr:`app_appbuilder_template`, as a git tag or the SHA of a commit.

    Set it with ``SMARTER_APP_APPBUILDER_TEMPLATE_VERSION``.

    :type: str
    :default: ``"v1.0.0"``
    """

    @before_field_validator(
        "app_appbuilder_provider",
        "app_appbuilder_model",
        "app_appbuilder_template",
        "app_appbuilder_template_version",
    )
    def validate_app_appbuilder_llm(cls, v: Optional[str], info: ValidationInfo) -> str:
        """Validates App Builder's provider, model and repository template: the default if the value is empty.

        Args:
            v (Optional[str]): The setting's value.
            info (ValidationInfo): The field that is validated.
        Returns:
            str: The validated value.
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
    A global maximum number of data row results that can be returned by any Smarter plugin.

    This setting helps to prevent excessive data retrieval that could impact performance
    or lead to resource exhaustion. Plugins should respect this limit when querying
    data sources and returning results to ensure efficient operation of the platform.
    :type: int
    :default: ``50``
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("app_llmtool_plugin_max_data_results")
    def parse_app_llmtool_plugin_max_data_results(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'plugin_max_data_results' field.

        Args:
            v (Optional[Union[int, str]]): the plugin_max_data_results value to validate
        Returns:
            int: The validated plugin_max_data_results.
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
    The url of the Smarter Extension registry's index.

    The registry lists the extensions that administrators may install from the Django admin
    console, their versions, and their publishers' trust badges. The platform checks it daily
    for updates to installed extensions. Its signature, at the same url with ``.sig``
    appended, is verified with :attr:`extension_registry_public_key`.
    :type: str
    :default: ``"https://smarter-sh.github.io/extensions-registry/index.json"``
    """

    @before_field_validator("app_llmtool_extension_registry_url")
    def validate_app_llmtool_extension_registry_url(cls, v: Optional[str]) -> str:
        """Validates the 'extension_registry_url' field: an https url, or the default if empty.

        Args:
            v (Optional[str]): the url.

        Returns:
            str: The validated url.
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
    The Ed25519 public key, base64, that verifies the signature of the extension registry's index.

    It is public, not a secret. While it is empty, the registry is disabled: extensions can
    only be installed from uploaded archives, and updates are not checked.
    :type: str
    :default: ``""``
    """

    app_mcpserver_rate_limit: int = Field(
        1200,
        ge=0,
        description="The maximum number of requests per minute that one client IP address may send to the MCPServer's endpoints without a credential. 0 disables the limit.",
        title="MCP Server Rate Limit",
    )
    """
    The maximum number of requests per minute that one client IP address may send to the MCPServer's endpoints without a credential.

    The MCPServer, :mod:`smarter.apps.backoffice.mcpserver`, serves its public tools without authentication, so the limit
    protects the platform's database from a client that floods it. Requests beyond the limit
    are answered ``429 Too Many Requests`` until the minute ends. A request with a staff api key,
    or one that the platform signed for its own MCPClients, counts against
    :attr:`app_mcpserver_rate_limit_key` instead, and one whose address is unknown against
    :attr:`app_mcpserver_rate_limit_unknown`. 0 disables the limit.
    :type: int
    :default: ``1200``
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_rate_limit_key: int = Field(
        1200,
        ge=0,
        description="The maximum number of requests per minute to the MCPServer's endpoints for one api key, or one user of the platform's own MCPClients. 0 disables the limit.",
        title="MCP Server Rate Limit per Key",
    )
    """
    The maximum number of requests per minute to the MCPServer's endpoints for one api key, or one user of the platform's own MCPClients.

    A request to the staff-only endpoint with a valid api key counts against its key, and one that
    the platform signed for the user who is chatting with an LLMClient counts against that user,
    so that clients behind one address don't share one budget. The platform's own requests for
    nobody in particular, e.g. the hourly refresh of its MCPClients' catalogs, share one more.
    0 disables the limit.
    :type: int
    :default: ``1200``
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_rate_limit_unknown: int = Field(
        300,
        ge=0,
        description="The maximum number of requests per minute that all clients whose address is unknown may send to the MCPServer's endpoints together. 0 disables the limit.",
        title="MCP Server Rate Limit for Unknown Addresses",
    )
    """
    The maximum number of requests per minute that all clients whose address is unknown may send to the MCPServer's endpoints together.

    A request without a credential whose public address can't be determined, e.g. one that reaches
    the platform without its proxies' headers, can't be told apart from any other, so all of them
    share one budget, lower than one address's. 0 disables the limit.
    :type: int
    :default: ``300``
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_rate_limit_tool_calls: int = Field(
        120,
        ge=0,
        description="The maximum number of tools/call messages per minute to the MCPServer's endpoints, for each address, key or user. 0 disables the limit.",
        title="MCP Server Tool Call Rate Limit",
    )
    """
    The maximum number of ``tools/call`` messages per minute to the MCPServer's endpoints, for each address, key or user.

    A tool call costs far more than ``tools/list`` or ``ping``: it searches an index, reads
    GitHub, or reads the platform's logs. So each client that the request limits count, an address,
    an api key, a user or the unknown addresses together, may also send only this many tool calls a
    minute. Each call in a batch counts. 0 disables the limit.
    :type: int
    :default: ``120``
    :raises SmarterConfigurationError: If the value is not a non-negative integer.
    """

    app_mcpserver_operations_allowed_cidrs: list[str] = Field(
        [],
        description="The networks, as CIDR ranges separated by commas, from which an api key may call the MCPServer's staff-only operations endpoint. Empty for anywhere.",
        examples=[["203.0.113.0/24", "2001:db8::/32"]],
        title="MCP Server Operations Allowed Networks",
    )
    """
    The networks, as CIDR ranges, from which an api key may call the MCPServer's staff-only operations endpoint.

    ``/api/v1/mcp/smarter-operations/`` reads the platform's logs and runs its operations tools, so an installation
    can keep it reachable only from its VPN or its office: a request with an api key from any other address is
    answered ``403 Forbidden`` before the key is checked. Requests that the platform signs itself, for the staff
    user who is chatting with an LLMClient, aren't limited: their signature proves where they come from. The
    address is the one that the platform's own proxies report, never one that the client wrote (issue #1303).
    Each key may also have :attr:`~smarter.apps.core.drf.models.SmarterAuthToken.allowed_networks` of its own. Empty,
    the default, for anywhere.
    :type: list[str]
    :default: ``[]``
    :raises SmarterConfigurationError: If a value isn't a CIDR range or an address.
    """

    @before_field_validator("app_mcpserver_operations_allowed_cidrs")
    def parse_app_mcpserver_operations_allowed_cidrs(cls, v: Optional[Union[str, list[str]]]) -> list[str]:
        """
        Validate the operations endpoint's networks: CIDR ranges, as a list or separated by commas.

        :param v: The value.
        :returns: The networks, in their canonical form.
        :raises SmarterConfigurationError: If a value isn't a CIDR range or an address.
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
        """Validates the 'mcpserver_rate_limit' field.

        Args:
            v (Optional[Union[int, str]]): the mcpserver_rate_limit value to validate
        Returns:
            int: The validated mcpserver_rate_limit.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit", v, field_default(cls, "app_mcpserver_rate_limit"), minimum=0
        )

    @before_field_validator("app_mcpserver_rate_limit_key")
    def parse_app_mcpserver_rate_limit_key(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'app_mcpserver_rate_limit_key' field.

        Args:
            v (Optional[Union[int, str]]): the app_mcpserver_rate_limit_key value to validate
        Returns:
            int: The validated app_mcpserver_rate_limit_key.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit_key", v, field_default(cls, "app_mcpserver_rate_limit_key"), minimum=0
        )

    @before_field_validator("app_mcpserver_rate_limit_unknown")
    def parse_app_mcpserver_rate_limit_unknown(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'app_mcpserver_rate_limit_unknown' field.

        Args:
            v (Optional[Union[int, str]]): the app_mcpserver_rate_limit_unknown value to validate
        Returns:
            int: The validated app_mcpserver_rate_limit_unknown.
        """
        return parse_int_setting(
            "app_mcpserver_rate_limit_unknown", v, field_default(cls, "app_mcpserver_rate_limit_unknown"), minimum=0
        )

    @before_field_validator("app_mcpserver_rate_limit_tool_calls")
    def parse_app_mcpserver_rate_limit_tool_calls(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'app_mcpserver_rate_limit_tool_calls' field.

        Args:
            v (Optional[Union[int, str]]): the app_mcpserver_rate_limit_tool_calls value to validate
        Returns:
            int: The validated app_mcpserver_rate_limit_tool_calls.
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
    The default LLM provider to use for language model interactions.

    This setting specifies which language model provider should be used by default
    for processing natural language tasks. It determines the backend service that
    will handle requests for language generation, understanding, and other related functions.

    :type: str
    :default: ``"openai"``
    :raises SmarterConfigurationError: If the value is not a valid LLM provider name
    """

    @before_field_validator("llm_default_provider")
    def validate_llm_default_provider(cls, v: Optional[str]) -> Optional[str]:
        """Validates the `llm_default_provider` field.

        Args:
            v (Optional[str]): The LLM default provider value to validate.

        Returns:
            Optional[str]: The validated LLM default provider.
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
    The model of :attr:`llm_default_provider` that a plugin's prompt uses when its manifest names none.

    :type: str
    :default: ``"gpt-6-luna"``
    :raises SmarterConfigurationError: If the value is not a non-empty string.
    """

    @before_field_validator("llm_default_model")
    def validate_llm_default_model(cls, v: Optional[str]) -> str:
        """Validates the `llm_default_model` field: the default if it is empty.

        Args:
            v (Optional[str]): The model's name.
        Returns:
            str: The validated model's name.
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
    The default system role prompt to use for language model interactions.

    This setting provides the default system role prompt that guides the behavior
    of the language model during interactions. It helps define the context and
    tone of the responses generated by the model.

    :type: str
    :default: ``"You are a helpful llmclient. ..."``, which asks the LLM to call its tools
    :raises SmarterConfigurationError: If the value is not a string.
    """

    @before_field_validator("llm_default_system_role")
    def validate_llm_default_system_role(cls, v: Optional[str]) -> Optional[str]:
        """Validates the `llm_default_system_role` field.

        Args:
            v (Optional[str]): The LLM default system role value to validate.

        Returns:
            Optional[str]: The validated LLM default system role.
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
    The default temperature to use for language model interactions.

    This setting controls the randomness of the language model's output.
    A lower temperature (e.g., 0.0) results in more deterministic and focused
    responses, while a higher temperature (e.g., 1.0) produces more diverse
    and creative outputs.

    :type: float
    :default: ``1.0``
    :raises SmarterConfigurationError: If the value is not a float between 0.
    """

    @before_field_validator("llm_default_temperature")
    def validate_openai_default_temperature(cls, v: Optional[float]) -> float:
        """Validates the `llm_default_temperature` field.

        Args:
            v (Optional[float]): The LLM default temperature value to validate.
        Returns:
            float: The validated LLM default temperature.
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
    The default maximum number of tokens to generate for language model interactions.

    This setting specifies the upper limit on the number of tokens that the language
    model can generate in response to a single request. It helps control the length
    of the output and manage resource usage.

    :type: int
    :default: ``2048``
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("llm_default_max_tokens")
    def validate_openai_default_max_completion_tokens(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the `llm_default_max_tokens` field.

        Args:
            v (Optional[int]): The LLM default max tokens value to validate.

        Returns:
            int: The validated LLM default max tokens.
        """
        return parse_int_setting("llm_default_max_tokens", v, field_default(cls, "llm_default_max_tokens"))

    prompt_threads: int = Field(
        32,
        ge=1,
        description="The threads in each web server process that run streamed chat prompts.",
        title="Prompt Threads",
    )
    """
    The threads in each web server process that run streamed chat prompts, at most.

    A prompt holds its thread for as long as it runs, mostly waiting on the LLM and its tools, so
    the threads are cheap. A process runs this many prompts at once, and queues the next ones. The
    pool is the prompts' own, apart from the event loop's default executor, where Django renders
    error pages and asyncio resolves host names. See :func:`smarter.apps.backoffice.prompt.progress.executor.prompt_executor`.

    Set it with ``SMARTER_PROMPT_THREADS``.

    :type: int
    :default: 32 if it is not set.
    :raises SmarterConfigurationError: If the value is not a positive integer.
    """

    @before_field_validator("prompt_threads")
    def parse_prompt_threads(cls, v: Optional[Union[int, str]]) -> int:
        """Validates the 'prompt_threads' field.

        Args:
            v (Optional[Union[int, str]]): the prompt_threads value to validate
        Returns:
            int: The validated prompt_threads.
        """
        return parse_int_setting("prompt_threads", v, field_default(cls, "prompt_threads"))


__all__ = ["LLMSettings"]
