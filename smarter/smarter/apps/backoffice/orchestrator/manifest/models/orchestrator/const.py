"""
The constants of the Orchestrator manifest: its kind, and the limits of its semantic routes.

:mod:`smarter.apps.backoffice.orchestrator.manifest.models.orchestrator.spec` validates a manifest with them.
"""

from smarter_types import SAMKinds

MANIFEST_KIND = SAMKinds.ORCHESTRATOR.value
"""The manifest's ``kind``: ``Orchestrator``."""

DEFAULT_ROUTE_THRESHOLD = 0.3
"""
The similarity that an objective must reach to take a ``semantic_router`` route that sets no threshold.

Measured with ``text-embedding-3-small`` and three example prompts per route: paraphrased requests scored 0.34 to 0.67
for the right route, and unrelated ones at most 0.23 for any.
"""

MAX_UTTERANCES = 50
"""The most example prompts of one ``semantic_router`` route."""

MAX_UTTERANCE_LENGTH = 1000
"""The most characters of one example prompt."""
