"""
Describes the operations under ``/api/v1/plugins/`` for the OpenAPI document.

They are the list of the plugins that the user owns, of every kind, and the retrieve of one plugin's manifest. The
llmtool app serves them, but the document names them after their resource, the plugin. Plugins are created and changed
by applying their manifests, with the cli api.
"""

from smarter.apps.backoffice.api.v1.contract.models import OpenApiPathItem
from smarter.apps.backoffice.api.v1.contract.openapi.builders import (
    API_KEY_ONLY,
    READ_PERMISSION,
    ApiFamily,
    integer_id,
    rest_read,
)
from smarter.apps.backoffice.llmtool.contract.models import PluginApiPluginMeta

PLUGIN = "plugin"
"""A plugin of any kind, as the descriptions and the operations' ids name it."""

PLUGINS = ApiFamily(
    name=PLUGIN,
    resource=PLUGIN,
    urlconf="smarter.apps.backoffice.llmtool.api.v1.urls",
    description="The {plural}' REST reads.",
)
"""The plugins' family, named after its resource rather than after the llmtool app, which serves it."""


def plugin_paths() -> dict[str, OpenApiPathItem]:
    """
    Return the plugins' REST reads, relative to the server's ``/api/v1``.

    :returns: The paths, e.g. ``{"/plugins/": ...}``.
    """
    family = PLUGINS
    resource = family.resource
    return {
        family.path(): OpenApiPathItem(
            get=rest_read(
                family.operation_id("list"),
                f"List {family.plural}",
                f"The {family.plural} that the user owns, newest first: their metadata.",
                family.tag,
                PluginApiPluginMeta.__name__,
                many=True,
                parameters=[],
                note=API_KEY_ONLY,
            )
        ),
        family.path("{plugin_id}/"): OpenApiPathItem(
            get=rest_read(
                family.operation_id("retrieve"),
                family.a_capitalized,
                f"{family.a_capitalized}'s manifest, if the user may read the {resource}. It is served only while "
                "the platform's ALLOW_API_GET switch is active, and answers 405 otherwise.",
                family.tag,
                "SAMManifest",
                many=False,
                parameters=[integer_id("plugin_id", f"The {resource}'s id.")],
                note=READ_PERMISSION,
            )
        ),
    }


__all__ = ["PLUGINS", "plugin_paths"]
