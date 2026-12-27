"""
The limits, reserved names and well-known keys of annotations, the notes that other software attaches to resources.

- **Limits**: ``ANNOTATION_KEY_*`` and :data:`ANNOTATIONS_TOTAL_MAX_BYTES` say how long a key may be, and how much one
  resource may hold. They are those of Kubernetes, so a team that already annotates its Kubernetes objects can use the
  same keys and values here. :mod:`smarter.apps.core.annotation.validation` enforces them.
- **Reserved names**: :data:`RESERVED_ANNOTATION_PREFIXES` are the domains whose keys belong to Smarter itself.
- **Where a resource came from**: ``SOURCE_REPOSITORY_ANNOTATION``, ``SOURCE_PATH_ANNOTATION`` and
  ``SOURCE_COMMIT_ANNOTATION`` are keys that Smarter writes. When ``manage.py load_from_github`` applies the manifests
  of a Git repository, it notes on each resource the repository, the file and, if it is known, the commit, so that
  someone who finds the resource later knows where to change it.
- **Search**: :data:`ANNOTATION_SELECTOR_PARAM` is the query parameter with which the CLI's ``get`` API filters
  resources by annotation.
"""

from django.utils.translation import gettext_noop

namespace = "annotation"
presentation_app_name = gettext_noop("Annotation")
"""
The app's display name, e.g. in the Django admin.

It is translated where it is displayed.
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
"""
The path of the manifest that a resource was applied from, relative to the root of its repository.

For example, ``src/frontoffice/llm-clients/stackademy.yaml``. See :data:`SOURCE_REPOSITORY_ANNOTATION`.
"""

SOURCE_COMMIT_ANNOTATION = "smarter.sh/source-commit"
"""The commit of :data:`SOURCE_REPOSITORY_ANNOTATION` that the manifest was applied from."""

ANNOTATION_SELECTOR_PARAM = "annotation"
"""
The query parameter of the CLI's ``get`` API that holds an annotation selector.

For example, ``?annotation=acme.com/crm-id=42``. Repeat it to state several requirements, all of which must match.
"""
