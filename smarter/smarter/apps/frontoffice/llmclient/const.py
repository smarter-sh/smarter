"""Constants for the llmclient app."""

import os

from django.utils.translation import gettext_noop

namespace = "llmclient"
presentation_app_name = gettext_noop("LLMClient")

HERE = os.path.abspath(os.path.dirname(__file__))
EXAMPLE_MANIFESTS_REPOSITORY_URL = "https://github.com/smarter-sh/example-manifests"
"""
The community-supported collection of example manifests, one folder per kind.

Its Guardrails, CustomDomain, Budgets, MCPClients, LLMHostComputes, LLMHosts, Proxies, Vectorstores,
plugins and LLMClients. ``manage.py load_from_github`` applies all of them for the Smarter admin in
``manage.py initialize_platform``, and the plugins and LLMClients for each account's admin in
``manage.py initialize_account``.
"""
STACKADEMY_REPOSITORY_URL = "https://github.com/smarter-sh/stackademy"
"""
The Stackademy project: the manifests of the fictional Stackademy code academy's AI resources.

Its Secrets, Connections, plugins, LLMClients and Budget. ``manage.py load_from_github`` applies
them, for the Smarter admin in ``manage.py initialize_platform``, and for each account's admin in
``manage.py initialize_account``. ``manage.py verify_stackademy`` prompts its LLMClients.
"""

EXPERIMENT_NAME_MAX_LENGTH = 50
"""
The longest name of an A/B test, ``spec.config.experiment.name``, or of one of its variants: the length of the.

columns that record them, in the prompt app's ``ExperimentAssignment`` and ``ContentChoice``.
"""

LLMCLIENT_LISTVIEW_CACHE_KIND = "LLMClient"
"""The LLMClient list's name in the list view cache.

See :mod:`smarter.apps.core.account.api.web.listview`.
"""

LLMCLIENT_LISTVIEW_CACHE_MODELS = (
    "llmclient.LLMClient",
    "llmclient.LLMClientAPIKey",
    "customdomain.CustomDomain",
    "customdomain.CustomDomainDNS",
    "llmclient.LLMClientExtensions",
    "llmclient.LLMClientGuardrails",
    "llmclient.LLMClientMCPClients",
    "llmclient.LLMClientPlugin",
    "llmclient.LLMClientVectorsearches",
    "guardrail.Guardrail",
    "llmtool.PluginMeta",
    "mcpclient.MCPClient",
    "orchestrator.OrchestratorHarness",
    "vectorsearch.Vectorsearch",
)
"""The models whose changes alter what the LLMClient list shows: the LLMClient, the rows that it.

nests, and the resources whose names it shows.
"""

TASK_NAME_PREFIX = "smarter.apps.llmclient.tasks"
"""
The start of every llmclient task's Celery name, e.g. ``smarter.apps.llmclient.tasks.create_llmclient_request.create_llmclient_request``.

Each task names itself with it, so that it keeps the name it had when Celery named it after its module, before the app
moved into ``smarter.apps.frontoffice``: Celery Beat's schedule and the messages already waiting in Redis use that name.
"""
