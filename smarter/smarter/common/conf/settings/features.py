# pylint: disable=no-member,no-self-argument,unused-argument,R0801
"""
Turn features of the platform on and off, and configure debugging and logging.

An operator doesn't always need the entire platform. For example, an instructor may want students to see only the
resources that a course covers. For each kind of resource, a setting ``app_<name>_enable`` determines whether the web
console serves its pages. All are on by default:

.. code-block:: console

    SMARTER_APP_GUARDRAIL_ENABLE=false

A setting removes the pages of a resource, not the resource itself. Existing resources remain in the database, and
LLMClients that use them continue to work.

The web console's terminal is off by default, because it gives superusers a shell in the server's container.

These settings apply when a process starts. Features that an administrator can turn on and off while the platform runs
are Waffle switches. See :mod:`smarter.lib.django.waffle`.
"""

import logging
from typing import Optional, Union

from pydantic import BaseModel, Field, ValidationInfo, model_validator

from smarter.common.conf.const import THE_EMPTY_SET
from smarter.common.conf.util import before_field_validator, field_default
from smarter.common.exceptions import SmarterConfigurationError


class FeatureSettings(BaseModel):
    """
    Declare the settings that enable features, debugging and logging.

    A boolean setting is True if the text of its environment variable is ``true``, ``1``, ``t``, ``y`` or ``yes``,
    regardless of case. Any other text is False, including ``on``.
    """

    debug_mode: bool = Field(
        False,
        description="True if debug mode is enabled. This enables verbose logging and other debug features.",
        title="Debug Mode",
    )
    """
    Whether debug mode is enabled.

    It changes the default of :attr:`log_level` to ``logging.DEBUG``. DEBUG messages can contain the conversations of
    users, so don't enable it permanently in production.

    Environment variable: ``SMARTER_DEBUG_MODE``

    :type: bool
    :default: False
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("debug_mode")
    def parse_debug_mode(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`debug_mode`, e.g. ``yes``, to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "debug_mode")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate debug_mode: {v}")

    dump_defaults: bool = Field(
        False,
        description="True if default values should be dumped for debugging purposes.",
        title="Dump Defaults",
    )
    """
    Whether to output the default values of the settings on startup, for debugging.

    Environment variable: ``SMARTER_DUMP_DEFAULTS``

    :type: bool
    :default: False
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("dump_defaults")
    def parse_dump_defaults(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`dump_defaults`, e.g. ``yes``, to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "dump_defaults")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate dump_defaults: {v}")

    # new in 0.13.26
    # True if developer mode is enabled. Used as a means to configure a production
    # Docker container to run locally for student use.
    developer_mode: bool = Field(
        False,
        description="True if developer mode is enabled. Used as a means to configure a production Docker container to run locally for student use.",
        title="Developer Mode",
    )
    """
    Whether the production Docker image runs on a local computer, e.g. for students.

    Environment variable: ``SMARTER_DEVELOPER_MODE``

    :type: bool
    :default: False
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("developer_mode")
    def parse_developer_mode(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`developer_mode`, e.g. ``yes``, to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "developer_mode")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate developer_mode: {v}")

    app_console_manifest_dropzone_enable: bool = Field(
        True,
        description="True if the file drop zone feature is enabled based on the current environment.",
        title="Enable File Drop Zone",
    )
    """
    Whether the web console has a drop zone, to which users can drag a manifest in order to apply it.

    Environment variable: ``SMARTER_APP_CONSOLE_MANIFEST_DROPZONE_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_console_manifest_dropzone_enable")
    def parse_app_console_manifest_dropzone_enable(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`app_console_manifest_dropzone_enable` to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_console_manifest_dropzone_enable")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate app_console_manifest_dropzone_enable: {v}")

    # -------------------------------------------------------------------------
    # One flag per SAM resource app. Each one mounts, or leaves out, the app's
    # web console urls. See smarter.urls.console. All of them default to True.
    # -------------------------------------------------------------------------
    app_connection_enable: bool = Field(
        True,
        description="True if the web console serves the Connection pages. Set with SMARTER_APP_CONNECTION_ENABLE.",
        title="Enable Connection",
    )
    """
    Whether the web console serves the Connection pages, under ``/connection/``.

    Environment variable: ``SMARTER_APP_CONNECTION_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_guardrail_enable: bool = Field(
        True,
        description="True if the web console serves the Guardrail pages. Set with SMARTER_APP_GUARDRAIL_ENABLE.",
        title="Enable Guardrail",
    )
    """
    Whether the web console serves the Guardrail pages, under ``/guardrail/``.

    Environment variable: ``SMARTER_APP_GUARDRAIL_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_appbuilder_enable: bool = Field(
        True,
        description="True if the web console serves Smarter App Builder. Set with SMARTER_APP_APPBUILDER_ENABLE.",
        title="Enable App Builder",
    )
    """
    Whether the web console serves Smarter App Builder, under ``/app-builder/``.

    Environment variable: ``SMARTER_APP_APPBUILDER_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_catalog_enable: bool = Field(
        True,
        description="True if the web console serves the Catalog pages. Set with SMARTER_APP_CATALOG_ENABLE.",
        title="Enable Catalog",
    )
    """
    Whether the web console serves the Catalog pages, under ``/catalog/``.

    Environment variable: ``SMARTER_APP_CATALOG_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_interview_enable: bool = Field(
        True,
        description="True if the web console serves the Interview pages. Set with SMARTER_APP_INTERVIEW_ENABLE.",
        title="Enable Interview",
    )
    """
    Whether the web console serves the Interview pages, under ``/interview/``.

    Environment variable: ``SMARTER_APP_INTERVIEW_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_llmclient_enable: bool = Field(
        True,
        description="True if the web console serves the LLMClient pages. Set with SMARTER_APP_LLMCLIENT_ENABLE.",
        title="Enable LLMClient",
    )
    """
    Whether the web console serves the LLMClient pages, under ``/llmclient/``.

    It doesn't affect the chat and config endpoints of deployed LLMClients.

    Environment variable: ``SMARTER_APP_LLMCLIENT_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_llmhost_enable: bool = Field(
        True,
        description="True if the web console serves the LLMHost pages. Set with SMARTER_APP_LLMHOST_ENABLE.",
        title="Enable LLMHost",
    )
    """
    Whether the web console serves the LLMHost pages, under ``/llmhost/``.

    Environment variable: ``SMARTER_APP_LLMHOST_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_llmtool_enable: bool = Field(
        True,
        description="True if the web console serves the LLMTool and Extension pages. Set with SMARTER_APP_LLMTOOL_ENABLE.",
        title="Enable LLMTool",
    )
    """
    Whether the web console serves the LLMTool pages, under ``/llm-tools/``, and the Extension pages.

    Environment variable: ``SMARTER_APP_LLMTOOL_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_mcpclient_enable: bool = Field(
        True,
        description="True if the web console serves the MCPClient pages. Set with SMARTER_APP_MCPCLIENT_ENABLE.",
        title="Enable MCPClient",
    )
    """
    Whether the web console serves the MCPClient pages, under ``/mcpclient/``.

    Environment variable: ``SMARTER_APP_MCPCLIENT_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_orchestrator_enable: bool = Field(
        True,
        description="True if the web console serves the Orchestrator pages. Set with SMARTER_APP_ORCHESTRATOR_ENABLE.",
        title="Enable Orchestrator",
    )
    """
    Whether the web console serves the Orchestrator pages, under ``/orchestrator/``.

    Environment variable: ``SMARTER_APP_ORCHESTRATOR_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_provider_enable: bool = Field(
        True,
        description="True if the web console serves the Provider pages. Set with SMARTER_APP_PROVIDER_ENABLE.",
        title="Enable Provider",
    )
    """
    Whether the web console serves the Provider pages, under ``/provider/``.

    Environment variable: ``SMARTER_APP_PROVIDER_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_secret_enable: bool = Field(
        True,
        description="True if the web console serves the Secret pages. Set with SMARTER_APP_SECRET_ENABLE.",
        title="Enable Secret",
    )
    """
    Whether the web console serves the Secret pages, under ``/secret/``.

    Environment variable: ``SMARTER_APP_SECRET_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_storage_enable: bool = Field(
        True,
        description="True if apps may have databases and file stores. Set with SMARTER_APP_STORAGE_ENABLE.",
        title="Enable Storage",
    )
    """
    Whether the web console serves the Database and FileStore pages, under ``/storage/``.

    Environment variable: ``SMARTER_APP_STORAGE_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_vectorsearch_enable: bool = Field(
        True,
        description="True if the web console serves the VectorSearch pages. Set with SMARTER_APP_VECTORSEARCH_ENABLE.",
        title="Enable VectorSearch",
    )
    """
    Whether the web console serves the VectorSearch pages, under ``/vectorsearch/``.

    Environment variable: ``SMARTER_APP_VECTORSEARCH_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_vectorstore_enable: bool = Field(
        True,
        description="True if the vectorstore feature is enabled based on the current environment.",
        title="Enable Vectorstore",
    )
    """
    Whether the platform serves the VectorStore pages, under ``/vectorstore/``, and the endpoints of their api.

    Environment variable: ``SMARTER_APP_VECTORSTORE_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_customdomain_enable: bool = Field(
        True,
        description="True if the custom domain feature is enabled based on the current environment.",
        title="Enable CustomDomain",
    )
    """
    Whether the platform supports custom domains.

    If it is False, the web console doesn't serve the CustomDomain pages, under ``/customdomain/``, and the broker of
    the kind isn't registered, so a manifest of a CustomDomain can't be applied.

    Environment variable: ``SMARTER_APP_CUSTOMDOMAIN_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    app_proxy_enable: bool = Field(
        True,
        description="True if the proxy feature is enabled based on the current environment.",
        title="Enable Proxy",
    )
    """
    Whether the platform serves the Proxy pages, under ``/proxy/``, and the endpoints of their api.

    Environment variable: ``SMARTER_APP_PROXY_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator(
        "app_appbuilder_enable",
        "app_catalog_enable",
        "app_connection_enable",
        "app_customdomain_enable",
        "app_guardrail_enable",
        "app_interview_enable",
        "app_llmclient_enable",
        "app_llmhost_enable",
        "app_llmtool_enable",
        "app_mcpclient_enable",
        "app_orchestrator_enable",
        "app_provider_enable",
        "app_proxy_enable",
        "app_secret_enable",
        "app_storage_enable",
        "app_vectorsearch_enable",
        "app_vectorstore_enable",
    )
    def parse_enable_sam_app(cls, v: Optional[Union[bool, str]], info: ValidationInfo) -> bool:
        """
        Convert the text of a setting that enables the pages of a resource to a boolean.

        :param v: The value.
        :param info: The validation context, which contains the name of the field, e.g. ``app_guardrail_enable``.
        :returns: The value, or the default of the field if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        field_name = str(info.field_name)
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            default = field_default(cls, field_name)
            return bool(default)
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate {field_name}: {v}")

    app_console_server_logs_enable: bool = Field(
        True,
        description="True if the terminal app feature is enabled based on the current environment.",
        title="Enabled Terminal App",
    )
    """
    Whether the web console serves the Server Logs window, which displays Smarter's log.

    Environment variable: ``SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE``

    :type: bool
    :default: True
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_console_server_logs_enable")
    def parse_enabled_terminal_app(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`app_console_server_logs_enable` to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_console_server_logs_enable")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate app_console_server_logs_enable: {v}")

    app_console_terminal_enable: bool = Field(
        False,
        description=(
            "True if superusers can open a bash shell inside the server's container from the web console's "
            "Terminal page. Off by default."
        ),
        title="Enable Web Console Terminal",
    )
    """
    Whether superusers can open a bash shell in the server's container from the web console.

    The shell runs as the operating system user of the server, and has access to its environment variables and
    credentials. It runs in the container that accepts the connection. See
    :mod:`smarter.apps.backoffice.console.views.terminal_emulator.api.consumers`.

    Environment variable: ``SMARTER_APP_CONSOLE_TERMINAL_ENABLE``

    :type: bool
    :default: False
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("app_console_terminal_enable")
    def parse_app_console_terminal_enable(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`app_console_terminal_enable` to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "app_console_terminal_enable")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate app_console_terminal_enable: {v}")

    platform_static_files_on_cdn: bool = Field(
        False,
        description=(
            "True if the platform's static files, the web console's scripts among them, are uploaded to the "
            "environment's S3 bucket and served from its CDN. Off by default: the server serves them."
        ),
        title="Static Files on the CDN",
    )
    """
    Whether the CDN of the environment serves the static files, instead of the server.

    If True, ``initialize_platform`` uploads the static files to the S3 bucket of the environment, under ``static/``, on
    each deployment, and ``STATIC_URL`` is a url of the CDN, e.g. ``https://cdn.platform.example.com/static/``. The
    setting requires AWS, and is otherwise ignored with a warning. See :doc:`ADR-035 </adr/035-single-page-app>`.

    Environment variable: ``SMARTER_PLATFORM_STATIC_FILES_ON_CDN``

    :type: bool
    :default: False
    :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
    """

    @before_field_validator("platform_static_files_on_cdn")
    def parse_platform_static_files_on_cdn(cls, v: Optional[Union[bool, str]]) -> bool:
        """
        Convert the text of :attr:`platform_static_files_on_cdn` to a boolean.

        :param v: The value.
        :returns: The value, or the default if the value is empty.
        :raises SmarterConfigurationError: If the value is neither a boolean nor a string.
        """
        if isinstance(v, bool):
            return v
        if v in THE_EMPTY_SET:
            return field_default(cls, "platform_static_files_on_cdn")
        if isinstance(v, str):
            return v.lower() in ["true", "1", "t", "y", "yes"]

        raise SmarterConfigurationError(f"could not validate static_files_on_cdn: {v}")

    log_level: int = Field(
        logging.INFO,
        ge=0,
        le=50,
        description="The platform's Python logging level: DEBUG, INFO, WARNING, ERROR or CRITICAL, or its number. Set with SMARTER_LOG_LEVEL.",
        examples=["DEBUG", "INFO", logging.WARNING],
        title="Logging Level",
    )
    """
    The logging level of the platform, as a name, e.g. ``DEBUG``, or a number, e.g. ``10``.

    Environment variable: ``SMARTER_LOG_LEVEL``

    :type: int
    :default: ``logging.DEBUG`` in debug mode, or else ``logging.INFO``. See :meth:`derive_log_level`.
    :raises SmarterConfigurationError: If the value is neither the name nor the number of a logging level.
    """

    @before_field_validator("log_level")
    def parse_log_level(cls, v: Optional[Union[int, str]]) -> int:
        """
        Convert the name or number in :attr:`log_level` to the number of a logging level.

        :param v: The value.
        :returns: The number of the logging level.
        :raises SmarterConfigurationError: If the value is neither the name nor the number of a logging level.
        """
        if isinstance(v, bool):
            raise SmarterConfigurationError(f"log_level {v} is a bool, not a logging level.")
        if isinstance(v, int):
            return v
        if not isinstance(v, str):
            raise SmarterConfigurationError(f"log_level of type {type(v)} is not a logging level.")
        text = v.strip()
        if text.isdigit():
            return int(text)
        level = logging.getLevelNamesMapping().get(text.upper())
        if level is None:
            raise SmarterConfigurationError(f"log_level {v} is not one of DEBUG, INFO, WARNING, ERROR or CRITICAL.")
        return level

    @model_validator(mode="before")
    @classmethod
    def derive_log_level(cls, data: object) -> object:
        """
        Set :attr:`log_level` to ``DEBUG`` in debug mode, or to ``INFO`` otherwise, unless the operator has set it.

        :param data: The input data of all settings, before validation.
        :returns: The data, including the logging level.
        """
        if not isinstance(data, dict):
            return data
        if "log_level" in data:
            return data
        debug_mode = data.get("debug_mode", field_default(cls, "debug_mode"))
        if isinstance(debug_mode, str):
            debug_mode = debug_mode.lower() in ["true", "1", "t", "y", "yes"]
        derived = dict(data)
        if debug_mode is True:
            derived["log_level"] = logging.DEBUG
        else:
            derived["log_level"] = logging.INFO
        return derived

    verbose_logging: bool = Field(
        False,
        description="Whether to enable verbose logging for debugging purposes.",
        examples=[True, False],
        title="Verbose Logging",
    )
    """
    Whether to log additional messages, for debugging.

    Environment variable: ``SMARTER_VERBOSE_LOGGING``

    :type: bool
    :default: False
    """

    @property
    def log_level_name(self) -> str:
        """
        The name of :attr:`log_level`, e.g. ``INFO``, for display.

        :type: str
        """
        return logging.getLevelName(self.log_level)


__all__ = ["FeatureSettings"]
