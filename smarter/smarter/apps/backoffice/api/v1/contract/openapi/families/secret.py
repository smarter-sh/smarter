"""
Describes the operations under ``/api/v1/secrets/`` for the OpenAPI document.

They are a list and a retrieve of the Secrets of the user's accounts. Their responses hold a Secret's metadata, e.g. its
name, and never its value. A Secret is created and changed by applying its manifest, with the cli api.
"""

from smarter_types import SAMKinds

from smarter.apps.backoffice.api.v1.contract.models import OpenApiPathItem
from smarter.apps.backoffice.api.v1.contract.openapi.builders import (
    ApiFamily,
    integer_id,
    rest_read,
)
from smarter.apps.core.secret.const import namespace
from smarter.apps.core.secret.contract.models import SecretApiSecret

SECRETS = ApiFamily(
    name=namespace,
    resource=SAMKinds.SECRET.value,
    urlconf="smarter.apps.core.secret.api.v1.urls",
    description="The {plural}' REST reads: their metadata, never their values.",
)
"""The Secrets' family."""


def secret_paths() -> dict[str, OpenApiPathItem]:
    """
    Return the Secrets' REST reads, relative to the server's ``/api/v1``.

    A Secret's value is never returned.

    :returns: The paths, e.g. ``{"/secrets/": ...}``.
    """
    family = SECRETS
    return {
        family.path(): OpenApiPathItem(
            get=rest_read(
                family.operation_id("list"),
                f"List {family.plural}",
                f"The {family.plural} of the user's accounts: their metadata, never their values.",
                family.tag,
                SecretApiSecret.__name__,
                many=True,
                parameters=[],
            )
        ),
        family.path("{id}/"): OpenApiPathItem(
            get=rest_read(
                family.operation_id("retrieve"),
                family.a_capitalized,
                f"{family.a_capitalized} of the user's accounts: its metadata, never its value.",
                family.tag,
                SecretApiSecret.__name__,
                many=False,
                parameters=[integer_id("id", f"The {family.resource}'s numeric id.")],
            )
        ),
    }


__all__ = ["SECRETS", "secret_paths"]
