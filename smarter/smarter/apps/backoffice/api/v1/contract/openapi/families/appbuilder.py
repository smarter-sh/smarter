"""
The OpenAPI documentation of the routes that ``smarter app connect`` calls, under ``/api/v1/cli/app/`` (ADR-052).

The cli command connects a folder on the user's computer to an App Builder project. The request and response models are
those of :mod:`smarter.apps.frontoffice.appbuilder.folder.contract`.
"""

from smarter.apps.backoffice.api.v1.contract.models import OpenApiPathItem
from smarter.apps.backoffice.api.v1.contract.openapi.builders import (
    API_KEY_ONLY,
    ApiFamily,
    json_body,
    rest_operation,
)
from smarter.apps.frontoffice.appbuilder.const import namespace
from smarter.apps.frontoffice.appbuilder.folder.contract import (
    ConnectedRequest,
    ConnectRequest,
    ConnectResponse,
    FolderAccepted,
    NextResponse,
    ResultRequest,
    SyncRequest,
    SyncResponse,
)

APP_BUILDER = ApiFamily(
    name=namespace,
    resource="App Builder project",
    urlconf="smarter.apps.frontoffice.appbuilder.api.cli.urls",
    description="How smarter app connect connects a folder on a person's computer to one of their {plural}.",
    tag_name=namespace,
    mount="cli/app",
)
"""The API family of the ``smarter app connect`` routes."""

OPERATIONS = (
    (
        "connect",
        "Connect a folder to an App Builder project",
        "Connect a folder to one of the user's projects, in place of any other. A cli that knows another version of this "
        "contract gets 426, and a project that isn't the user's 404.",
        ConnectRequest,
        ConnectResponse,
    ),
    (
        "sync",
        "Compare a connected folder with its project",
        "Send what the folder has, and get what to write, delete and send. Repeat it until there is nothing to do, and "
        "again whenever a file changes. A connection that ended, or that another one replaced, gets 409, here and below.",
        SyncRequest,
        SyncResponse,
    ),
    (
        "next",
        "Wait for the next operation in a connected folder",
        "The answer comes as soon as there is something to do, or without an operation after about 24 seconds. Ask again "
        "either way.",
        ConnectedRequest,
        NextResponse,
    ),
    (
        "result",
        "Say what became of an operation",
        "Answer the operation that the last request returned.",
        ResultRequest,
        FolderAccepted,
    ),
    ("disconnect", "Disconnect a folder", "End the connection.", ConnectedRequest, FolderAccepted),
)
"""The name, summary, description, request model and response model of each route."""


def appbuilder_paths() -> dict[str, OpenApiPathItem]:
    """
    Return the OpenAPI path items of the ``smarter app connect`` routes.

    :returns: The path items, keyed by path relative to the server's ``/api/v1``, e.g. ``{"/cli/app/connect/": ...}``.
    """
    paths = {}
    for name, summary, description, request, response in OPERATIONS:
        operation = rest_operation(
            APP_BUILDER.operation_id(name),
            summary,
            f"{description} {API_KEY_ONLY}",
            APP_BUILDER.tag,
            response.__name__,
            parameters=[],
            request_body=json_body(request.__name__),
        )
        paths[APP_BUILDER.path(f"{name}/")] = OpenApiPathItem(post=operation)
    return paths


__all__ = ["APP_BUILDER", "appbuilder_paths"]
