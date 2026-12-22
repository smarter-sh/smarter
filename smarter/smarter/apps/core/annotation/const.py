"""Constants of Smarter annotations, which follow Kubernetes annotations."""

from django.utils.translation import gettext_noop

namespace = "annotation"
presentation_app_name = gettext_noop("Annotation")
"""The app's name as people read it, e.g. in the Django admin.

Translated where it is shown.
"""

ANNOTATION_KEY_PREFIX_MAX_LENGTH = 253
"""The longest key prefix, a DNS subdomain such as ``acme.com``, as in Kubernetes."""

ANNOTATION_KEY_SEGMENT_MAX_LENGTH = 63
"""The longest segment of a key's name, the parts between slashes, as in Kubernetes."""

ANNOTATION_KEY_MAX_LENGTH = ANNOTATION_KEY_PREFIX_MAX_LENGTH + 1 + ANNOTATION_KEY_SEGMENT_MAX_LENGTH
"""The longest key, 317 characters: the longest key that Kubernetes accepts."""

ANNOTATIONS_TOTAL_MAX_BYTES = 256 * 1024
"""The most that one resource's annotations, keys and values together, may hold: 256 KiB, as in Kubernetes."""

RESERVED_ANNOTATION_PREFIXES = ("smarter.sh",)
"""
Key prefixes that belong to the Smarter platform, as ``kubernetes.io`` belongs to Kubernetes.

A prefix's subdomains are reserved too, e.g. ``llmclient.smarter.sh``. Manifests may carry
these keys, but only Smarter's own code registers handlers for them.
"""

SOURCE_REPOSITORY_ANNOTATION = "smarter.sh/source-repository"
"""
The repository that a resource was applied from, e.g. ``https://github.com/smarter-sh/stackademy``.

``manage.py load_from_github`` sets it, as Flux and Argo CD annotate the Kubernetes objects that they apply from git.
"""

SOURCE_PATH_ANNOTATION = "smarter.sh/source-path"
"""The manifest's file, relative to the root of :data:`SOURCE_REPOSITORY_ANNOTATION`, e.g. ``data/manifests/website/llm-clients/stackademy.yaml``."""

SOURCE_COMMIT_ANNOTATION = "smarter.sh/source-commit"
"""The commit of :data:`SOURCE_REPOSITORY_ANNOTATION` that the manifest was applied from."""

ANNOTATION_SELECTOR_PARAM = "annotation"
"""The query parameter of the cli ``get`` api that holds an annotation selector, e.g. ``?annotation=acme.com/crm-id=42``."""
