# pylint: disable=E1101
"""
Constants of the platform.

A value that depends on the environment belongs in :mod:`smarter.common.conf.settings` instead.
"""

import importlib.util
import os
from pathlib import Path
from typing import Dict

SMARTER_LOCAL_PORT = 9357
SMARTER_ACCOUNT_NUMBER = "3141-5926-5359"
# The platform admin's Account's name. It is a valid manifest name (snake_case), so that describe Account
# returns the name that get Account lists, and applying the described manifest finds the same account.
SMARTER_ADMIN_ACCOUNT_NAME = "smarter_admin_account"
SMARTER_API_SUBDOMAIN = "api"


SMARTER_CHAT_SESSION_KEY_NAME = "session_key"
"""
The name of a chat's session key, as a field of the Prompt, a parameter of the chat api, and a browser cookie.

The web console and Smarter Chat define the same constant, and the values must match.
"""

# This is a custom attribute that can be added to the request
# to indicate that the request is an internal API request. This
# is used to bypass DRF authentication and permission checks in the API views.
SMARTER_IS_INTERNAL_API_REQUEST = "smarter_is_internal_api_request"


HERE = os.path.abspath(os.path.dirname(__file__))  # smarter/smarter/common
PROJECT_ROOT = str(Path(HERE).parent)  # smarter/smarter
PYTHON_ROOT = str(Path(PROJECT_ROOT).parent)  # smarter
REPO_ROOT = str(Path(PYTHON_ROOT).parent)  # ./


def load_version() -> Dict[str, str]:
    """
    Load the platform's version module, without importing the ``smarter`` package.

    :returns: The attributes of ``smarter/__version__.py``.
    :raises ImportError: If the module can't be loaded.
    """
    version_file_path = os.path.join(PROJECT_ROOT, "__version__.py")
    spec = importlib.util.spec_from_file_location("__version__", version_file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load version file: {version_file_path}")
    version_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(version_module)
    return version_module.__dict__


VERSION = load_version()
AUTHOR = "Lawrence P. McDaniel - https://lawrencemcdaniel.com"


# pylint: disable=too-few-public-methods
class SmarterEnvironments:
    """The environments that Smarter can run in."""

    LOCAL = "local"
    ALPHA = "alpha"
    BETA = "beta"
    NEXT = "next"
    PROD = "prod"
    all = [LOCAL, ALPHA, BETA, NEXT, PROD]
    aws_environments = [ALPHA, BETA, NEXT, PROD]


class SmarterKubernetesPodKinds:
    """
    The kinds of pod that the platform runs, which are the values of ``SERVICE_TYPE``.

    The Helm chart sets ``SERVICE_TYPE`` on each Deployment and Job, and docker-compose sets it on each service.
    ``smarter_settings.service_type`` validates it against :attr:`all`. For the credentials that each kind needs, see
    :class:`SmarterPodCapabilities` and ADR-038.
    """

    API = "api"
    WORKER = "worker"
    WORKER_INFRASTRUCTURE = "worker-infrastructure"
    BEAT = "beat"
    WORKER_TOOLS = "worker-tools"
    WORKER_EXTENSIONS = "worker-extensions"
    JOB_INIT = "job-init"
    JOB_MIGRATE = "job-migrate"
    JOB_BACKUP = "job-backup"
    BASTION = "bastion"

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
    """The HTTP methods that the Smarter api uses."""

    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    all = [GET, POST, PUT, PATCH, DELETE]
