"""
The ``initialize_platform`` command, the one place where a Smarter platform is initialized.

The Helm chart's init job runs it on every deployment, and ``make docker-init`` runs it in the local environment. They
call nothing else, so every step that a platform needs before its first user, such as the admin user, the built-in
Providers or the example resources, is run by this command. Every step can run any number of times.

.. code-block:: console

    python manage.py initialize_platform --username admin --email admin@example.com
"""

import time

from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.core.platform.console.app import mark_console_uploaded
from smarter.apps.frontoffice.llmclient.const import (
    EXAMPLE_MANIFESTS_REPOSITORY_URL,
    STACKADEMY_REPOSITORY_URL,
)
from smarter.common.conf import smarter_settings
from smarter.common.const import SMARTER_ACCOUNT_NUMBER, SmarterEnvironments
from smarter.lib import logging
from smarter.lib.django import collectstatic
from smarter.lib.django.management.base import SmarterCommand
from smarter.lib.typing import SmarterDictType

logger = logging.getSmarterLogger(__name__)


class Command(SmarterCommand):
    """
    Initialize the platform: its users, built-in components and example resources.

    A step that fails is logged, and the next one runs. The failure of an essential step, such as the upload of the
    static files, also makes the command fail once every step has run, so that the init job reports it. See
    :meth:`handle` for the steps.
    """

    def add_arguments(self, parser):
        """
        Add the ``--username``, ``--email`` and ``--password`` options, which describe the platform's superuser.

        :param parser: The command's parser.
        """
        parser.add_argument(
            "--username",
            type=str,
            help="The username of the platform's superuser. Default: smarter_settings.platform_admin_username (SMARTER_PLATFORM_ADMIN_USERNAME), or 'admin'.",
        )
        parser.add_argument(
            "--email",
            type=str,
            help="The email address of the user to associate with this Secret. If not provided, a default email will be assigned.",
        )
        parser.add_argument(
            "--password",
            type=str,
            help="The password of the superuser and the example users. Default: smarter_settings.platform_admin_password (SMARTER_PLATFORM_ADMIN_PASSWORD), or 'smarter' when running locally.",
        )

    def upload_static_files(self) -> None:
        """
        Upload the static files to the CDN's bucket with collectstatic, and log what it did.

        It uploads the files whose content changed: see smarter.lib.django.collectstatic. It runs
        silently, and an upload of every file, e.g. to a new bucket, can take minutes, so the log says
        when it starts, and then how many files it checked, how many of them it uploaded, and how long
        that took.

        :raises Exception: Whatever collectstatic raises; the caller decides what a failure means.
        """
        logger.info("uploading the static files to the CDN's bucket")
        started = time.monotonic()
        # an instance, not the command's name, so that its lists of files can be read afterwards.
        command = collectstatic.Command()
        call_command(command, interactive=False, verbosity=0)
        seconds = time.monotonic() - started
        changed_count = len(command.copied_files) + len(command.symlinked_files)
        unchanged_count = len(command.unmodified_files)
        total_count = changed_count + unchanged_count
        logger.info(
            "checked %s static files, and uploaded the %s that were new or changed, in %.0fs",
            total_count,
            changed_count,
            seconds,
        )

    # pylint: disable=broad-except
    def rename_stackademy_resources(self, username: str) -> None:
        """
        Move every account's Stackademy plugins to Stackademy's renamed Secrets and Connections.

        It runs after ``load_from_github``, which applies the renamed resources.
        ``manage.py rename_stackademy_resources`` moves the plugins from the old resources to them, and deletes the old
        ones that nothing uses. A failure is logged, not raised: the old resources keep working until the next
        deployment tries again.

        :param username: The Smarter admin, who owns the renamed resources.
        """
        try:
            call_command("rename_stackademy_resources", username=username)
        except (Exception, SystemExit) as e:
            logger.error("failed: %s", e)

    # pylint: disable=broad-except
    def call_command_or_log(self, failure: str, name: str, **options) -> None:
        """
        Run a command that may fail without stopping the others, and log its failure.

        :param failure: What failed, for the log, e.g. ``initialize providers``.
        :param name: The command's name.
        :param options: The command's options.
        """
        try:
            call_command(name, **options)
        except (Exception, SystemExit) as e:
            logger.error("Failed to %s: %s", failure, e)

    # pylint: disable=broad-except
    def handle(self, *args, **options):
        """
        Run every step of the initialization.

        1. Create the admin user and the example user.
        2. Upload the static files to the CDN's bucket, if the platform serves them from its CDN.
        3. Initialize the components, such as the Waffle switches, the Providers, the official extensions and App
           Builder.
        4. Load the example manifests from https://github.com/smarter-sh/example-manifests, and delete the example
           resources whose manifests were removed from it.
        5. Load the Stackademy project from https://github.com/smarter-sh/stackademy, and verify its LLMClients.
        6. Verify the DNS configuration, and record the Kubernetes cluster's resources in the ledger.

        Deploying an LLMClient creates its DNS record and Kubernetes ingress, so the example LLMClients are deployed
        everywhere except in the local environment, where they are only applied.

        :param args: Unused.
        :param options: The command's options. The username and password default to the settings, so that the init job
            passes no password on its command line.
        :raises CommandError: If there is no admin password outside the local environment, or an essential step failed.
        """
        self.handle_begin()

        username, email, password = self._admin_credentials(options)
        deploy = smarter_settings.environment != SmarterEnvironments.LOCAL

        self._create_users(username, email, password)

        # Initialize Smarter platform components. A failure of most steps is logged, and the next step
        # runs. A failure in ``fatal`` is also logged, and makes this command exit with code 1 once every
        # step has run, so that the init job fails.
        # ---------------------------------------------------------------------
        fatal: list[str] = []
        self._upload_static_files_to_cdn(fatal)
        self._initialize_components(username, fatal)
        self._load_examples(username, deploy, fatal)
        self._verify_infrastructure()

        if fatal:
            raise CommandError(f"initialize_platform completed, but these steps failed: {', '.join(fatal)}")
        self.handle_completed_success()

    def _admin_credentials(self, options: SmarterDictType) -> tuple[str, str, str]:
        """
        Return the username, email and password of the platform's admin user.

        :param options: The command's options.
        :returns: The ``--username``, ``--email`` and ``--password`` options, or their defaults: the
            settings' admin username, ``<username>@<platform root domain>``, and the settings' admin
            password, or ``smarter`` in the local environment.
        :raises CommandError: If there is no password, outside the local environment.
        """
        username = options.get("username") or smarter_settings.platform_admin_username

        email = options.get("email")
        if not email:
            email = f"{username}@{smarter_settings.platform_root_domain}"
            self.stdout.write(f"No email was given for the admin user {username}. Using {email}.")

        password = options.get("password")
        if not password and smarter_settings.platform_admin_password:
            password = smarter_settings.platform_admin_password.get_secret_value()
        if not password:
            if smarter_settings.environment != SmarterEnvironments.LOCAL:
                raise CommandError(
                    "An administrator password is required outside the local environment: "
                    "set SMARTER_PLATFORM_ADMIN_PASSWORD, or pass --password."
                )
            password = "smarter"
            self.stdout.write(self.style.WARNING(f"No password provided, using the default value: {password}"))
        return username, email, password

    def _create_users(self, username: str, email: str, password: str) -> None:
        """
        Create the Smarter Account's admin user, and its example user, ``customer_user``.

        :param username: The admin's username.
        :param email: The admin's email address.
        :param password: The password of both users.
        """
        # create Smarter Account and admin User.
        # ---------------------------------------------------------------------
        call_command("create_smarter_admin", username=username, password=password, email=email)
        call_command(
            "create_user",
            account_number=SMARTER_ACCOUNT_NUMBER,
            username="customer_user",
            email=f"customer@{smarter_settings.platform_root_domain}",
            password=password,
            first_name="Customer",
            last_name="User",
        )

    # pylint: disable=broad-except
    def _upload_static_files_to_cdn(self, fatal: list[str]) -> None:
        """
        Upload the static files to the CDN's bucket, when the platform serves them from its CDN.

        :param fatal: The names of the steps whose failure fails the command. ``collectstatic`` is
            appended to it if the upload fails.
        """
        if not smarter_settings.platform_static_files_on_cdn:
            return
        try:
            # the static files, the web console's scripts among them, to the environment's S3 bucket, which
            # its CDN serves. It adds and replaces files, and deletes none, so a page that a browser opened
            # before this deployment keeps loading its scripts. See smarter.lib.django.static_storage.
            self.upload_static_files()
            # only now do the console's pages point at the CDN: until then, the server serves this build.
            mark_console_uploaded()
        except (Exception, SystemExit) as e:
            # fatal: this deployment's pages would load scripts that the CDN doesn't have.
            logger.error("Failed to upload the static files to the CDN's bucket: %s", e)
            fatal.append("collectstatic")

    # pylint: disable=broad-except
    def _initialize_components(self, username: str, fatal: list[str]) -> None:
        """
        Initialize the platform's components, from its Waffle switches to its vector store providers.

        In order: the Waffle switches, the doodles, the Smarter project's index, the bootstrap Secrets, the Providers
        and their prices, the llmtool api keys, the Proxy report lists, the official extensions, the storage of users'
        apps, App Builder and the vector store providers.

        :param username: The Smarter admin, who owns App Builder's resources.
        :param fatal: The names of the steps whose failure fails the command. ``install_official_extensions`` is
            appended to it if it fails.
        """
        # the builtin Waffle switches, for feature flagging.
        self.call_command_or_log("initialize Waffle switches", "initialize_waffle")

        try:
            # the sign-in page's doodle: its theme catalog, on the current base scene, then a week of doodles.
            call_command("load_doodle_themes")
            call_command("plan_doodles")
        except (Exception, SystemExit) as e:
            logger.error("Failed to load and plan the sign-in page's doodles: %s", e)

        # queued for the Celery worker, which downloads the repositories from GitHub: the
        # smarter_project_* MCPClients of example-manifests read them through the platform's MCP server.
        self.call_command_or_log(
            "queue the indexing of The Smarter Project's repositories", "index_smarter_project", queue=True
        )
        # the Smarter admin's Secrets from the bootstrap folder (issue #1099): the built-in Providers', the search
        # services' and the managed vector databases' keys, which the next commands find as Secrets.
        self.call_command_or_log("initialize the bootstrap secrets", "initialize_bootstrap_secrets")
        # the builtin LLM providers: openai, metaai, googleai, ...
        self.call_command_or_log("initialize providers", "initialize_providers")
        # the Tavily and Brave Search api key Secrets, which the example manifests' WebsearchPlugins
        # and ImageSearchPlugins name.
        self.call_command_or_log("initialize the llmtool api keys", "initialize_llmtool_api_keys")
        # the first recipient of the Proxies' month-end usage report: the platform's admin, on a new platform only.
        self.call_command_or_log("initialize the Proxy report distribution lists", "initialize_proxy_report_lists")

        try:
            # after initialize_providers, whose Secrets, e.g. google_maps_api_key, configure the extensions.
            # Before the example manifests, whose LLMClients list the official extensions.
            call_command("install_official_extensions")
        except (Exception, SystemExit) as e:
            # fatal: the example LLMClients that use a missing official extension are skipped.
            logger.error("Failed to install the official extensions: %s", e)
            fatal.append("install_official_extensions")

        # the database server's stored procedures with which Smarter manages the databases of users' apps.
        self.call_command_or_log("initialize the storage of users' apps", "initialize_app_storage")

        # Smarter App Builder's LLMClient, MCPClient and Guardrails, whose manifests are in this repository. After
        # initialize_providers: its LLMClient uses the Provider that smarter_settings.app_appbuilder_provider names.
        self.call_command_or_log("initialize App Builder", "initialize_app_builder", username=username)

        # the managed vector databases' ApiConnections: Pinecone, Qdrant Cloud.
        self.call_command_or_log("initialize vectorstore providers", "initialize_vectorstore_providers")

    # pylint: disable=broad-except
    def _load_examples(self, username: str, deploy: bool, fatal: list[str]) -> None:
        """
        Load the example manifests and the Stackademy project from GitHub, and verify Stackademy's LLMClients.

        Also delete the example resources whose manifests were removed from their repository, and
        move the Stackademy plugins to its renamed Secrets and Connections.

        :param username: The Smarter admin, who owns the examples.
        :param deploy: Whether to deploy the LLMClients, which is done everywhere but in the local environment.
        :param fatal: The names of the steps whose failure fails the command. ``load_from_github`` is
            appended to it if the Stackademy project fails to load.
        """
        try:
            # The example manifests: the community-supported collection of every kind's examples, in their
            # own repository, which load_from_github applies in the order of their dependencies. After
            # initialize_providers, initialize_llmtool_api_keys, install_official_extensions and
            # initialize_vectorstore_providers: its Proxies, Guardrails and LLMClients name the built-in
            # Providers and their Secrets, its search plugins the llmtool api key Secrets, its LLMClients
            # the official extensions, and its Vectorstores the managed services' ApiConnections.
            # The Smarter admin owns them, so every account may use them, and each account also gets its own
            # copy of the plugins and LLMClients from initialize_account. Its LLMClients are deployed outside
            # the local environment. Its CustomDomain, example.com, is applied, not verified. Its Budgets
            # attach to nothing: each is created once, detached, and left as it is afterwards. A manifest
            # that names a resource that this platform doesn't have, e.g. an MCPClient whose Secret of a
            # third-party service no one has created, is skipped until it does. One that fails doesn't stop
            # the others.
            call_command(
                "load_from_github",
                url=EXAMPLE_MANIFESTS_REPOSITORY_URL,
                account_number=SMARTER_ACCOUNT_NUMBER,
                username=username,
                deploy=deploy,
                run_scripts=True,
                skip_missing_references=True,
            )
        except (Exception, SystemExit) as e:
            logger.error("Failed to load the example manifests from %s: %s", EXAMPLE_MANIFESTS_REPOSITORY_URL, e)

        try:
            # after the example manifests. load_from_github never deletes a resource whose manifest was removed
            # from its repository, e.g. the MCPClient of an MCP server endpoint that no longer exists, which
            # then fails every time it is used. This deletes those that the Smarter admin owns.
            call_command("delete_retired_examples", username=username)
        except (Exception, SystemExit) as e:
            logger.error("Failed to delete the retired example resources: %s", e)

        try:
            # The Stackademy project: the Secrets, Connections, plugins, LLMClients and Budget of a fictional
            # code academy, in their own repository, which load_from_github applies in the order of their
            # dependencies. After initialize_providers: its plugins and LLMClients use the openai Provider.
            # Its LLMClients are deployed as they are applied, outside the local environment. Its
            # ApiConnection's Secret is also the password of this platform's Stackademy course catalogue,
            # /api/v1/demos/stackademy/course-catalogue/. run_scripts runs the scripts that the repository's
            # scripts/scripts.yaml lists, before and after its manifests: Stackademy's pre script creates its
            # course database, stackademy, and its read-only users, which its SqlConnection connects to, as
            # SMARTER_SUBSYSTEM_SQL_ROOT_USERNAME. Only here: initialize_account loads each account's copy of the
            # manifests without running the scripts again.
            call_command(
                "load_from_github",
                url=STACKADEMY_REPOSITORY_URL,
                account_number=SMARTER_ACCOUNT_NUMBER,
                username=username,
                deploy=deploy,
                run_scripts=True,
            )
        except (Exception, SystemExit) as e:
            logger.error("Failed to load the Stackademy project from %s: %s", STACKADEMY_REPOSITORY_URL, e)
            fatal.append("load_from_github")

        self.rename_stackademy_resources(username)

        try:
            # after load_from_github. It prompts the Stackademy LLMClients, and exits when they don't work.
            call_command("verify_stackademy", account_number=SMARTER_ACCOUNT_NUMBER)
        except (Exception, SystemExit) as e:
            logger.error("The Stackademy LLMClients don't work: %s", e)

    # pylint: disable=broad-except
    def _verify_infrastructure(self) -> None:
        """
        Verify the DNS configuration, retarget the LLMClients' ingresses, and sync the ledger of infrastructure resources.

        A failure of each step is logged, and the next step runs.
        """
        try:
            call_command(
                "verify_dns_configuration"
            )  # if AWS is configured then Verify Route53 Hosted Zones and DNS records
        except (Exception, SystemExit) as e:
            logger.error("Failed to verify DNS configuration: %s", e)

        try:
            # the api's Kubernetes Service was renamed to smarter-api: point every deployed LLMClient's ingress
            # at it, before a later release removes the old Service. It does nothing without Kubernetes.
            call_command("retarget_llmclient_ingresses")
        except (Exception, SystemExit) as e:
            logger.error("Failed to retarget the LLMClient ingresses: %s", e)

        try:
            # read-only: record the Kubernetes cluster's resources in the ledger now, rather than
            # 15 minutes later when Celery Beat first runs it. It exits on failure, e.g. no cluster.
            call_command("sync_infrastructure_inventory")
        except (Exception, SystemExit) as e:
            logger.error("Failed to sync the infrastructure inventory: %s", e)
