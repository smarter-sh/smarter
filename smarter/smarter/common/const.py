# pylint: disable=E1101
"""
Constants that have the same value in every environment.

This module contains the values that several parts of the platform must agree on, such as the kinds of pod, the
credentials that each kind has, and the paths of the source code. A value that an operator can configure, or that
depends on the environment, belongs in :mod:`smarter.common.conf.settings` instead.

The main objects are:

- :class:`SmarterEnvironments`: the names of the environments, e.g. ``local`` and ``prod``
- :class:`SmarterKubernetesPodKinds`: the kinds of pod that run the platform, e.g. the web server and the workers
- :class:`SmarterPodCapabilities`: which kinds of pod have which credentials
- :data:`VERSION`: the version of the platform

The module doesn't import anything else from Smarter, so that every other module can import it, including those that run
before Django is set up.
"""

import importlib.util
import os
from pathlib import Path
from typing import Dict

SMARTER_LOCAL_PORT = 9357
"""The port of the web server in local development, i.e. of http://localhost:9357/."""

SMARTER_ACCOUNT_NUMBER = "3141-5926-5359"
"""
The number of the platform administrator's Account.

This Account owns the resources that belong to the platform itself, e.g. the bootstrap Secrets.
:mod:`smarter.apps.core.account.caching` finds it by this number, which is the same in every installation and isn't
confidential.
"""

SMARTER_ADMIN_ACCOUNT_NAME = "smarter_admin_account"
"""
The name of the platform administrator's Account, which ``manage.py create_smarter_admin`` creates.

It is in snake case, like the name of every resource in a manifest. The output of ``smarter describe account`` can
therefore be applied as a manifest, and refers to the same Account.
"""

SMARTER_API_SUBDOMAIN = "api"
"""The subdomain of the api and of deployed LLMClients, e.g. ``api`` in ``api.platform.example.com``."""


SMARTER_CHAT_SESSION_KEY_NAME = "session_key"
"""
The name of the session key, which identifies a conversation between a user and an LLMClient.

The key is a field of the Prompt model, a parameter of the chat api and a cookie of the browser, and all of them use
this name. The web console and Smarter Chat define the same constant, and the values must match.
"""

SMARTER_IS_INTERNAL_API_REQUEST = "smarter_is_internal_api_request"
"""
The attribute that marks a request object as internal, i.e. as sent by a view of Smarter to Smarter's own api.

The cli api doesn't require an API key for such a request, because its user is already signed in to the web console. A
client can't forge the mark, since it is an attribute of the Python object and not part of the HTTP request. See
:mod:`smarter.apps.core.account.mixins.request.mixin`.
"""


HERE = os.path.abspath(os.path.dirname(__file__))
"""The path of the folder of this module, ``smarter/smarter/common``."""

PROJECT_ROOT = str(Path(HERE).parent)
"""The path of the ``smarter`` Python package, ``smarter/smarter``, which contains ``__version__.py``."""

PYTHON_ROOT = str(Path(PROJECT_ROOT).parent)
"""The path of the folder that contains ``manage.py`` and the ``smarter`` package, i.e. ``smarter``."""

REPO_ROOT = str(Path(PYTHON_ROOT).parent)
"""The path of the root of the Git repository.

In a container, this is the home directory of the user.
"""


def load_version() -> Dict[str, str]:
    """
    Return the contents of ``smarter/__version__.py``, which is loaded by its path and not as part of the package.

    .. code-block:: python

        load_version()["__version__"]  # "9999.9999.9999.dev9999"

    :returns: The names that the file defines, and their values.
    :raises ImportError: If the file can't be loaded.
    """
    version_file_path = os.path.join(PROJECT_ROOT, "__version__.py")
    spec = importlib.util.spec_from_file_location("__version__", version_file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load version file: {version_file_path}")
    version_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(version_module)
    return version_module.__dict__


VERSION = load_version()
"""
The contents of ``smarter/__version__.py``.

``VERSION["__version__"]`` is the version of the platform, which the release workflow writes to the file. In a local
checkout it is ``9999.9999.9999.dev9999``.
"""

AUTHOR = "Lawrence P. McDaniel - https://lawrencemcdaniel.com"
"""The name and website of the author of Smarter."""


# pylint: disable=too-few-public-methods
class SmarterEnvironments:
    """
    The names of the environments in which the platform can run.

    An environment is a complete installation with its own domain, database and cloud resources.
    ``smarter_settings.environment`` contains the name of the current one, which determines among others the url of the
    platform. For example, ``alpha`` is located at ``alpha.platform.example.com``, and ``prod`` at
    ``platform.example.com``.

    .. code-block:: python

        SmarterEnvironments.PROD in SmarterEnvironments.aws_environments  # True
        SmarterEnvironments.LOCAL in SmarterEnvironments.aws_environments  # False
    """

    LOCAL = "local"
    """The development environment, which runs with docker-compose on the computer of a developer."""

    ALPHA = "alpha"
    """A pre-release environment, for the first tests of a change after it is deployed."""

    BETA = "beta"
    """A pre-release environment, for tests with a group of users."""

    NEXT = "next"
    """A pre-release environment, for the next version."""

    PROD = "prod"
    """The production environment.

    Its urls don't contain the name of the environment.
    """

    all = [LOCAL, ALPHA, BETA, NEXT, PROD]
    """The names of all environments."""

    aws_environments = [ALPHA, BETA, NEXT, PROD]
    """The names of the environments that run on AWS, i.e. all except :attr:`LOCAL`."""


class SmarterKubernetesPodKinds:
    """
    The kinds of pod that the platform runs, which are the values of ``SERVICE_TYPE``.

    The Helm chart sets ``SERVICE_TYPE`` on each Deployment and Job, and docker-compose sets it on each service.
    ``smarter_settings.service_type`` validates it against :attr:`all`. For the credentials that each kind needs, see
    :class:`SmarterPodCapabilities` and ADR-038.
    """

    API = "api"
    """The web server, which serves the web console, the api and deployed LLMClients."""

    WORKER = "worker"
    """The Celery worker that runs most background tasks, e.g. writing the journal and sending emails."""

    WORKER_INFRASTRUCTURE = "worker-infrastructure"
    """The Celery worker that runs the tasks that change cloud resources, e.g. creating DNS records and certificates."""

    BEAT = "beat"
    """The Celery Beat scheduler, which queues the periodic tasks."""

    WORKER_TOOLS = "worker-tools"
    """The Celery worker that executes the tool calls of LLMs, without access to the database."""

    WORKER_EXTENSIONS = "worker-extensions"
    """The Celery worker that executes the tool calls of Extensions, without access to the database."""

    JOB_INIT = "job-init"
    """The Job that initializes the platform during each deployment, with ``manage.py initialize_platform``."""

    JOB_MIGRATE = "job-migrate"
    """The Job that applies the database migrations during each deployment."""

    JOB_BACKUP = "job-backup"
    """The Job that backs up the database."""

    BASTION = "bastion"
    """The pod from which an operator administers the database manually."""

    labels: Dict[str, str] = {
        API: "the api server",
        WORKER: "the worker",
        WORKER_INFRASTRUCTURE: "the infrastructure worker",
        BEAT: "Celery Beat",
        WORKER_TOOLS: "the tool worker",
        WORKER_EXTENSIONS: "the Extension worker",
        JOB_INIT: "the init job",
        JOB_MIGRATE: "the migrate job",
        JOB_BACKUP: "the backup job",
        BASTION: "the bastion",
    }
    """The display name of each kind, for log messages."""

    all = list(labels)
    """Every kind of pod."""

    restricted = [WORKER_TOOLS, WORKER_EXTENSIONS]
    """The kinds that have no database, because they run code that the platform doesn't control (ADR-038)."""

    with_database = [API, WORKER, WORKER_INFRASTRUCTURE, BEAT, JOB_INIT, JOB_MIGRATE, JOB_BACKUP, BASTION]
    """The kinds that have a database, i.e. all except the :attr:`restricted` ones."""

    platform_database_users = [API, WORKER, WORKER_INFRASTRUCTURE, BEAT, JOB_INIT, JOB_MIGRATE]
    """
    The kinds whose Django process connects to the platform's database as the platform's own user.

    The backup Job and the bastion aren't included. They connect only as the database administrator or the backup
    account, and the Helm chart doesn't give them the credentials of the platform's user, so Django must not open its
    default connection there.
    """


class SmarterPodCapabilities:
    """
    The capabilities that require a credential, and the kinds of pod that have each one (ADR-038).

    A setting that holds a credential names its capability, e.g. ``HeldBy(*SmarterPodCapabilities.email)`` for the SMTP
    password, so that only those kinds of pod load it. See :mod:`smarter.common.conf.credentials`. These lists are
    independent of the Kubernetes Roles and IAM roles, of which there is one per kind of pod.
    """

    smarter_secrets = [
        SmarterKubernetesPodKinds.API,
        SmarterKubernetesPodKinds.WORKER,
        SmarterKubernetesPodKinds.WORKER_INFRASTRUCTURE,
        SmarterKubernetesPodKinds.JOB_INIT,
    ]
    """
    Encrypt and decrypt Smarter Secrets with the Fernet key.

    The workers need the values of Secrets, e.g. the api key of an LLMHost, and the init Job creates the bootstrap
    Secrets.
    """

    signing = [
        SmarterKubernetesPodKinds.API,
        SmarterKubernetesPodKinds.WORKER,
        SmarterKubernetesPodKinds.WORKER_INFRASTRUCTURE,
        SmarterKubernetesPodKinds.JOB_INIT,
    ]
    """
    Sign values with the Django ``SECRET_KEY`` that the app verifies, e.g. the unsubscribe token in an email.

    Celery Beat and the migrate Job sign nothing, and use a random key.
    """

    email = [
        SmarterKubernetesPodKinds.API,
        SmarterKubernetesPodKinds.WORKER,
        SmarterKubernetesPodKinds.WORKER_INFRASTRUCTURE,
        SmarterKubernetesPodKinds.JOB_INIT,
        SmarterKubernetesPodKinds.JOB_BACKUP,
    ]
    """Send email with the SMTP credentials."""

    aws = [
        SmarterKubernetesPodKinds.API,
        SmarterKubernetesPodKinds.WORKER,
        SmarterKubernetesPodKinds.WORKER_INFRASTRUCTURE,
        SmarterKubernetesPodKinds.JOB_INIT,
        SmarterKubernetesPodKinds.JOB_BACKUP,
        SmarterKubernetesPodKinds.BASTION,
    ]
    """
    Call AWS: S3, Route53, ACM and EKS.

    On Kubernetes, each of these kinds has an IAM role of its own, and no access key. Celery Beat and the migrate Job
    don't call AWS, and have no role.
    """

    edge_origin = [
        SmarterKubernetesPodKinds.API,
    ]
    """
    Verify the secret header that CloudFront adds to requests for the platform and api hosts.

    Only the app serves HTTP requests.
    """

    tool_calls = [
        SmarterKubernetesPodKinds.API,
        SmarterKubernetesPodKinds.WORKER,
        SmarterKubernetesPodKinds.WORKER_INFRASTRUCTURE,
        SmarterKubernetesPodKinds.JOB_INIT,
        SmarterKubernetesPodKinds.WORKER_TOOLS,
    ]
    """
    Encrypt and decrypt the tool calls that the tool worker runs, and their results.

    These are the kinds that make tool calls, and the tool worker.
    """

    extension_calls = [
        SmarterKubernetesPodKinds.API,
        SmarterKubernetesPodKinds.WORKER,
        SmarterKubernetesPodKinds.WORKER_INFRASTRUCTURE,
        SmarterKubernetesPodKinds.JOB_INIT,
        SmarterKubernetesPodKinds.WORKER_EXTENSIONS,
    ]
    """
    Encrypt and decrypt the tool calls that the Extension worker runs, and their results.

    These are the kinds that make tool calls, and the Extension worker. The key differs from that of :attr:`tool_calls`,
    so that neither worker can read the calls of the other.
    """

    job_logs = [
        SmarterKubernetesPodKinds.JOB_INIT,
        SmarterKubernetesPodKinds.JOB_BACKUP,
    ]
    """Post the log of a Job to Slack with ``manage.py email_job_log``."""

    slack_activity = [
        SmarterKubernetesPodKinds.WORKER,
    ]
    """
    Read the latest messages of the platform's Slack channel for the dashboard's Latest Runtime Activity widget.

    Celery Beat schedules :func:`smarter.apps.backoffice.console.tasks.community.refresh_slack_activity`, with which the
    worker caches the messages. The app reads the cache, and doesn't have the Slack token.
    """

    slack_actions = [
        SmarterKubernetesPodKinds.WORKER,
    ]
    """
    Post messages to Slack for the ``smarter_action_post_to_slack`` tool.

    See :mod:`smarter.apps.backoffice.llmtool.actions`.
    """

    database_admin = [
        SmarterKubernetesPodKinds.JOB_INIT,
        SmarterKubernetesPodKinds.JOB_BACKUP,
        SmarterKubernetesPodKinds.BASTION,
    ]
    """
    Administer the database server, as its administrator or the backup account.

    The init Job creates the database, its user and the backup account. The backup Job dumps the database with the
    backup account, or as the administrator if that account doesn't exist yet. The bastion is for manual administration.
    """


class SmarterHttpMethods:
    """
    The HTTP methods of requests to the Smarter api.

    .. code-block:: python

        "PATCH" in SmarterHttpMethods.all  # True
    """

    GET = "GET"
    """Reads a resource."""

    POST = "POST"
    """Executes a command, or creates a resource."""

    PUT = "PUT"
    """Replaces a resource."""

    PATCH = "PATCH"
    """Changes individual fields of a resource."""

    DELETE = "DELETE"
    """Deletes a resource."""

    all = [GET, POST, PUT, PATCH, DELETE]
    """Every method of this class."""
