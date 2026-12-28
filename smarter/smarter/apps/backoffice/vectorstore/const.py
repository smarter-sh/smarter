"""
Constants of the vectorstore app: its url namespace and name, its managed services, and its Celery tasks' names.

The names of the ApiConnections and Secrets are those that ``manage.py initialize_vectorstore_providers`` uses.
"""

import os

from django.utils.translation import gettext_noop

namespace = "vectorstore"
"""The app's url namespace, and the last part of its Django app's dotted name."""

presentation_app_name = gettext_noop("Vectorstore")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
HERE = os.path.abspath(os.path.dirname(__file__))
"""The absolute path of this app's folder."""

PINECONE_API_KEY_SECRET_NAME = "pinecone_api_key"
"""The name of the Smarter admin's Secret that holds the platform's Pinecone api key."""

PINECONE_CONNECTION_NAME = "pinecone"
"""The name of the built-in ApiConnection to Pinecone."""

PINECONE_API_URL = "https://api.pinecone.io"
"""The url of Pinecone's API."""

QDRANT_CLOUD_API_KEY_SECRET_NAME = "qdrant_cloud_api_key"
"""The name of the Smarter admin's Secret that holds the platform's Qdrant Cloud api key."""

QDRANT_CLOUD_CONNECTION_NAME = "qdrant_cloud"
"""The name of the built-in ApiConnection to Qdrant Cloud."""

TASK_NAME_PREFIX = "smarter.apps.vectorstore.tasks"
"""
The start of every vectorstore task's Celery name, e.g. ``smarter.apps.vectorstore.tasks.deploy_vectorstore``.

The tasks were one module, ``tasks.py``, and are now a package of modules. Each task names itself with this prefix
and its function's name, whatever its module, because Celery Beat's schedule and any message already waiting in
Redis use those names.
"""
