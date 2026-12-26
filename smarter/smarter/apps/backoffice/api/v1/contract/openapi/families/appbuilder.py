"""
The OpenAPI documentation of App Builder's routes.

- ``/api/v1/app-builder/``: the user's projects (ADR-057). The models are those of
  :mod:`smarter.apps.frontoffice.appbuilder.api.v1.contract`.
- ``/api/v1/cli/app/``: the routes that ``smarter app connect`` calls (ADR-052). The command connects a folder on the user's
  computer to a project. The models are those of :mod:`smarter.apps.frontoffice.appbuilder.folder.contract`.
"""

from smarter.apps.backoffice.api.v1.contract.models import (
    OpenApiMediaType,
    OpenApiOperation,
    OpenApiPathItem,
    OpenApiResponse,
    RestApiErrorResponse,
)
from smarter.apps.backoffice.api.v1.contract.openapi.builders import (
    API_KEY_ONLY,
    READ_ERROR,
    ApiFamily,
    json_body,
    json_response,
    path_string,
    query,
    ref,
    rest_operation,
    rest_read,
)
from smarter.apps.frontoffice.appbuilder.api.v1.contract import (
    AppBuilderApiProject,
    AppBuilderApiProjectDetail,
)
from smarter.apps.frontoffice.appbuilder.api.web.contract import (
    AppApplyRequest,
    AppApplyResult,
    AppFileContent,
    AppProjectNameRequest,
    AppSecretItem,
    AppSecretRequest,
    AppTeamRun,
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
from smarter.apps.frontoffice.appbuilder.live.contract import AppEvent

APP_BUILDER_PROJECTS = ApiFamily(
    name=f"{namespace}_project",
    resource="App Builder project",
    urlconf="smarter.apps.frontoffice.appbuilder.api.v1.urls",
    description="The user's {plural}: an application that App Builder designs with them in a conversation.",
    tag_name="app-builder",
)
"""The API family of the user's projects."""

OWN_PROJECTS = (
    "Requires an api key. A project is private to the user who created it: for anybody else, a superuser included, it "
    "does not exist."
)
"""The note of every operation on a project."""

PROJECT_ID = path_string("id", "The project's hashed id, e.g. rMTAwMDAxMgx.")
"""The path parameter that names a project."""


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


PROJECT_ACTIONS = (
    (
        "rename",
        "rename",
        "Rename an App Builder project",
        "Change the app's name.",
        AppProjectNameRequest,
        AppBuilderApiProject,
    ),
    (
        "secrets",
        "save_secret",
        "Save a Secret that an app requires",
        "Save the value, encrypted, in a Secret of the user's. The value is never returned. A Secret that App Builder "
        "hasn't requested gets 404.",
        AppSecretRequest,
        AppSecretItem,
    ),
    (
        "apply",
        "apply",
        "Apply an app's manifests",
        "Create or update the resources of the selected manifests, as the user. The response has the outcome of each, also "
        "if one failed.",
        AppApplyRequest,
        AppApplyResult,
    ),
    (
        "team/cancel",
        "cancel_team",
        "Cancel the run of App Builder's team",
        "Stop the team, and keep the files that it has written. 409 if it has no active run.",
        None,
        AppTeamRun,
    ),
)
"""The path, action, summary, description, request model and response model of each ``POST`` route of a project."""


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


def events_operation() -> OpenApiOperation:
    """
    Return the operation that streams a project's events.

    :returns: The operation.
    """
    family = APP_BUILDER_PROJECTS
    stream = OpenApiMediaType(
        schema_={
            "type": "string",
            "description": "Server-Sent Events: retry, then a ready event once the subscription is active, a message event "
            "per change, and keepalive comments. The stream ends after a while: open it again. Each event's data is JSON.",
        },
        x_smarter_events={"message": ref(AppEvent.__name__)},
    )
    return OpenApiOperation(
        operationId=family.operation_id("events"),
        summary=f"Stream the events of {family.a}",
        description="Receive a notification of each change to the project while it happens. An event says what to read "
        f"again, and contains only ids and statuses. A server with too many open streams answers 503. {OWN_PROJECTS}",
        tags=[family.tag],
        parameters=[PROJECT_ID],
        responses={
            "200": OpenApiResponse(description="The stream.", content={"text/event-stream": stream}),
            "default": json_response(READ_ERROR, RestApiErrorResponse.__name__),
        },
    )


def appbuilder_project_paths() -> dict[str, OpenApiPathItem]:
    """
    Return the OpenAPI path items of the user's projects.

    :returns: The path items, keyed by path relative to the server's ``/api/v1``, e.g. ``{"/app-builder/": ...}``.
    """
    family = APP_BUILDER_PROJECTS
    listed = rest_read(
        family.operation_id("list"),
        f"List {family.plural}",
        "The user's projects, most recently active first.",
        family.tag,
        AppBuilderApiProject.__name__,
        many=True,
        parameters=[],
        note=OWN_PROJECTS,
    )
    created = rest_operation(
        family.operation_id("create"),
        f"Create {family.a}",
        f"Create a project in the api key's account. App Builder chooses the name if it is empty. {API_KEY_ONLY}",
        family.tag,
        AppBuilderApiProject.__name__,
        parameters=[],
        status="201",
        request_body=json_body(AppProjectNameRequest.__name__),
    )
    retrieved = rest_read(
        family.operation_id("retrieve"),
        family.a_capitalized,
        "A project, with the state of its conversation, files, Secrets, folder and team. Its chat session is started if "
        "it has none. Continue the conversation with the chat api at chat.apiPath, which the user is charged for.",
        family.tag,
        AppBuilderApiProjectDetail.__name__,
        many=False,
        parameters=[PROJECT_ID],
        note=OWN_PROJECTS,
    )
    file = rest_read(
        family.operation_id("file"),
        f"Read a file of {family.a}",
        "The text of a file as the platform has it.",
        family.tag,
        AppFileContent.__name__,
        many=False,
        parameters=[
            PROJECT_ID,
            query("path", "The file's path, e.g. docs/Design.md.", {"type": "string"}, required=True),
        ],
        note=OWN_PROJECTS,
    )
    paths = {
        family.path(): OpenApiPathItem(get=listed, post=created),
        family.path("{id}/"): OpenApiPathItem(get=retrieved),
        family.path("{id}/file/"): OpenApiPathItem(get=file),
        family.path("{id}/events/"): OpenApiPathItem(get=events_operation()),
    }
    for suffix, action, summary, description, request, response in PROJECT_ACTIONS:
        operation = rest_operation(
            family.operation_id(action),
            summary,
            f"{description} {OWN_PROJECTS}",
            family.tag,
            response.__name__,
            parameters=[PROJECT_ID],
            request_body=json_body(request.__name__) if request is not None else None,
        )
        paths[family.path(f"{{id}}/{suffix}/")] = OpenApiPathItem(post=operation)
    return paths


__all__ = ["APP_BUILDER", "APP_BUILDER_PROJECTS", "appbuilder_paths", "appbuilder_project_paths"]
