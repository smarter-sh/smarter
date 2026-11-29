"""Constants for the vectorstore app."""

import os

from django.utils.translation import gettext_noop

namespace = "vectorstore"
presentation_app_name = gettext_noop("Vectorstore")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""
HERE = os.path.abspath(os.path.dirname(__file__))
PINECONE_API_KEY_SECRET_NAME = "pinecone_api_key"
PINECONE_CONNECTION_NAME = "pinecone"
PINECONE_API_URL = "https://api.pinecone.io"
QDRANT_CLOUD_API_KEY_SECRET_NAME = "qdrant_cloud_api_key"
QDRANT_CLOUD_CONNECTION_NAME = "qdrant_cloud"

TASK_NAME_PREFIX = "smarter.apps.vectorstore.tasks"
"""
The start of every vectorstore task's Celery name, e.g. ``smarter.apps.vectorstore.tasks.deploy_vectorstore``.

The tasks were one module, ``tasks.py``, and are now a package of modules. Each task names itself with this prefix
and its function's name, whatever its module, because Celery Beat's schedule and any message already waiting in
Redis use those names.
"""
