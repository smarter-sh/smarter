"""
The ``initialize_vectorstore_providers`` command, which creates the ApiConnections of Pinecone and Qdrant Cloud.

``manage.py initialize_platform`` runs it.
"""

from typing import Optional

from smarter.apps.backoffice.connection.models import ApiConnection
from smarter.apps.backoffice.vectorstore.const import (
    PINECONE_API_KEY_SECRET_NAME,
    PINECONE_API_URL,
    PINECONE_CONNECTION_NAME,
    QDRANT_CLOUD_API_KEY_SECRET_NAME,
    QDRANT_CLOUD_CONNECTION_NAME,
)
from smarter.apps.core.account.caching import smarter_cached_objects
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.models import Secret
from smarter.common.conf.env import get_env, is_missing_value
from smarter.lib import logging
from smarter.lib.django.management.base import SmarterCommand

logger = logging.getSmarterLogger(__name__)


class Command(SmarterCommand):
    """
    Create the ApiConnections that the built-in Vectorstore manifests use, one for each managed vector database service.

    The Smarter admin owns them. A service is skipped if its api key's Secret doesn't exist, or its url isn't set:

    - Pinecone: the ApiConnection ``pinecone``, with the Secret ``pinecone_api_key``.
    - Qdrant Cloud: the ApiConnection ``qdrant_cloud``, with the Secret ``qdrant_cloud_api_key``, and the url in the
      environment variable ``APP_VECTORSTORE_QDRANT_CLOUD_URL``.

    Each key's only source is its Secret (issue #1099), which ``initialize_bootstrap_secrets`` creates from the
    platform's bootstrap secrets, before this command runs. An ApiConnection that exists is updated.

    A self-hosted Qdrant database needs no ApiConnection: Smarter runs it, and generates its API key.

    .. code-block:: console

        python manage.py initialize_vectorstore_providers
    """

    help = "Create the ApiConnections of Pinecone and Qdrant Cloud, from their api key Secrets and APP_VECTORSTORE_QDRANT_CLOUD_URL."

    def connection(
        self, user_profile: UserProfile, name: str, base_url: str, secret: Secret, description: str
    ) -> ApiConnection:
        """
        Create or update an ApiConnection that uses an API key Secret.

        :param user_profile: The owner.
        :param name: The ApiConnection's name.
        :param base_url: The provider's API url.
        :param secret: The Secret that holds the API key.
        :param description: The provider's name, e.g. ``Pinecone``.
        :returns: The ApiConnection.
        """
        connection = ApiConnection.objects.filter(user_profile=user_profile, name=name).first()
        if connection is None:
            connection = ApiConnection(user_profile=user_profile, name=name)
        connection.kind = SAMKinds.API_CONNECTION.value
        connection.description = description
        connection.base_url = base_url
        connection.api_key = secret
        connection.auth_method = "token"
        connection.save()
        return connection

    def initialize(
        self,
        user_profile: UserProfile,
        name: str,
        url: Optional[str],
        secret_name: str,
        description: str,
    ) -> None:
        """
        Create or update a service's ApiConnection, or skip it, with a warning, if its Secret or url is missing.

        The key's only source is its Secret (issue #1099), which ``initialize_bootstrap_secrets`` creates from the
        platform's bootstrap secrets, or an admin sets in the web console or with ``smarter apply``.

        :param user_profile: The owner, the Smarter admin.
        :param name: The ApiConnection's name.
        :param url: The url of the service's API, or None.
        :param secret_name: The name of the Secret that holds the API key.
        :param description: The service's name, e.g. ``Pinecone``.
        """
        secret = Secret.objects.filter(user_profile=user_profile, name=secret_name).first()
        if secret is None or url is None or is_missing_value(url):
            self.stdout.write(
                self.style.WARNING(f"Skipped {description}: its Secret {secret_name}, or its url, is not set.")
            )
            return
        self.connection(user_profile, name, url, secret, description)
        self.stdout.write(self.style.SUCCESS(f"Created the ApiConnection {name}, for {description}."))

    def handle(self, *args, **options):
        """
        Create the ApiConnections of Pinecone and Qdrant Cloud, skipping a service without a Secret or a url.

        :param args: Not used.
        :param options: Not used.
        """
        self.handle_begin()
        user_profile = smarter_cached_objects.smarter_admin_user_profile
        try:
            self.initialize(
                user_profile,
                PINECONE_CONNECTION_NAME,
                PINECONE_API_URL,
                PINECONE_API_KEY_SECRET_NAME,
                "Pinecone",
            )
            self.initialize(
                user_profile,
                QDRANT_CLOUD_CONNECTION_NAME,
                get_env("APP_VECTORSTORE_QDRANT_CLOUD_URL", default=None),
                QDRANT_CLOUD_API_KEY_SECRET_NAME,
                "Qdrant Cloud",
            )
        except Exception as exc:  # pylint: disable=broad-exception-caught
            self.handle_completed_failure(exc, f"initialize_vectorstore_providers: {exc}")
            return
        self.handle_completed_success()
