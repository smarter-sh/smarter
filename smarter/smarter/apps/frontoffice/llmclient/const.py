"""Constants of the llmclient app: its names, the repositories of example manifests, and its cache and task names."""

import os

from django.utils.translation import gettext_noop

namespace = "llmclient"
"""The app's URL namespace, and the last part of its module's name."""

presentation_app_name = gettext_noop("LLMClient")
"""The app's name in the Django admin, marked for translation."""

HERE = os.path.abspath(os.path.dirname(__file__))
"""The directory of the llmclient app."""

EXAMPLE_MANIFESTS_REPOSITORY_URL = "https://github.com/smarter-sh/example-manifests"
"""
The repository of the community's example manifests, with one folder per kind.

``manage.py load_from_github`` applies them: all of them for the Smarter account's administrator, in
``manage.py initialize_platform``, and the plugins and LLMClients for each account's administrator, in
``manage.py initialize_account``.
"""
STACKADEMY_REPOSITORY_URL = "https://github.com/smarter-sh/stackademy"
"""
The repository of Stackademy, a fictional coding academy, with the manifests of its AI resources.

``manage.py load_from_github`` applies them for the Smarter account's administrator, in
``manage.py initialize_platform``, and for each account's administrator, in ``manage.py initialize_account``.
``manage.py verify_stackademy`` prompts its LLMClients.
"""

EXPERIMENT_NAME_MAX_LENGTH = 50
"""
The maximum length of the name of an A/B test, ``spec.config.experiment.name``, and of its variants.

It is the length of the columns that store them, in the prompt app's ``ExperimentAssignment`` and ``ContentChoice``.
"""

LLMCLIENT_LISTVIEW_CACHE_KIND = "LLMClient"
"""
The name of the LLMClient list in the list view cache.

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
"""
The models whose changes invalidate the cached LLMClient list.

They are the LLMClient, the rows that the list includes with it, and the resources whose names it displays.
"""

TASK_NAME_PREFIX = "smarter.apps.llmclient.tasks"
"""
The prefix of the names of the app's Celery tasks, e.g. ``smarter.apps.llmclient.tasks.verify_domain.verify_domain``.

It is the path of the tasks' package before the app moved into ``smarter.apps.frontoffice``. The names are explicit and
unchanged, because Celery Beat's schedule and the messages that wait in Redis refer to them.
"""
