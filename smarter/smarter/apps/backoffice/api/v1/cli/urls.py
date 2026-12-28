"""
The urls of the api of the ``smarter`` command-line interface, under ``/api/v1/cli/``.

.. list-table::
   :header-rows: 1

   * - Endpoint
     - Description
   * - apply/
     - Apply a manifest
   * - validate/
     - Validate a manifest, without applying it
   * - get/<kind>/
     - List the resources of a kind
   * - describe/<kind>/
     - Return the manifest of a resource
   * - example-manifest/<kind>/
     - Return an example manifest of a kind
   * - json-schema/<kind>/
     - Return the JSON Schema of a kind's manifest
   * - deploy/<kind>/
     - Deploy a resource
   * - undeploy/<kind>/
     - Undeploy a resource
   * - logs/<kind>/
     - Return a resource's logs
   * - documents/<kind>/
     - List, add or remove a Vectorstore's documents
   * - delete/<kind>/
     - Delete a resource
   * - prompt/<name>/
     - Send a prompt to an LLMClient
   * - prompt/config/<name>/
     - Return an LLMClient's configuration and the chat session
   * - resources/
     - Return the kinds of resource
   * - status/
     - Return the platform's status
   * - version/
     - Return detailed version information on the platform
   * - whoami/
     - Return the user and the account of the API key

``schema/<kind>`` redirects to ``json-schema/<kind>/``, for older clients.
"""

from django.urls import path, re_path
from django.views.generic.base import RedirectView

from smarter.common.utils import to_snake_case

from .const import namespace
from .views.apply import ApiV1CliApplyApiView
from .views.delete import ApiV1CliDeleteApiView
from .views.deploy import ApiV1CliDeployApiView
from .views.describe import ApiV1CliDescribeApiView
from .views.documents import ApiV1CliDocumentsApiView
from .views.get import ApiV1CliGetApiView
from .views.logs import ApiV1CliLogsApiView
from .views.manifest import ApiV1CliManifestApiView
from .views.nonbrokered.prompt import ApiV1CliPromptApiView
from .views.nonbrokered.prompt_config import ApiV1CliPromptConfigApiView
from .views.nonbrokered.resources import ApiV1CliResourcesApiView
from .views.nonbrokered.status import ApiV1CliStatusApiView
from .views.nonbrokered.version import ApiV1CliVersionApiView
from .views.nonbrokered.whoami import ApiV1CliWhoamiApiView
from .views.schema import ApiV1CliSchemaApiView
from .views.undeploy import ApiV1CliUndeployApiView
from .views.validate import ApiV1CliValidateApiView

app_name = namespace


class ApiV1CliReverseViews:
    """
    The url names of the cli api, one attribute for each command.

    Each name is made from the name of the command's view class, e.g. ``api_v1_cli_deploy_api_view``. Join it to
    :attr:`namespace` to find the url:

    .. code-block:: python

        from smarter.lib.django.shortcuts import reverse

        name = ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.deploy
        reverse(name, kwargs={"kind": "LLMClient"})   # "/api/v1/cli/deploy/LLMClient/"
    """

    namespace = f"api:v1:{namespace}:"
    """The start of every url name of the cli api, ``api:v1:cli:``."""

    manifest = to_snake_case(ApiV1CliManifestApiView.__name__)
    apply = to_snake_case(ApiV1CliApplyApiView.__name__)
    prompt = to_snake_case(ApiV1CliPromptApiView.__name__)
    chat_config = to_snake_case(ApiV1CliPromptConfigApiView.__name__)
    delete = to_snake_case(ApiV1CliDeleteApiView.__name__)
    deploy = to_snake_case(ApiV1CliDeployApiView.__name__)
    undeploy = to_snake_case(ApiV1CliUndeployApiView.__name__)
    describe = to_snake_case(ApiV1CliDescribeApiView.__name__)
    get = to_snake_case(ApiV1CliGetApiView.__name__)
    logs = to_snake_case(ApiV1CliLogsApiView.__name__)
    documents = to_snake_case(ApiV1CliDocumentsApiView.__name__)
    example_manifest = to_snake_case(ApiV1CliManifestApiView.__name__)
    status = to_snake_case(ApiV1CliStatusApiView.__name__)
    json_schema = to_snake_case(ApiV1CliSchemaApiView.__name__)
    version = to_snake_case(ApiV1CliVersionApiView.__name__)
    whoami = to_snake_case(ApiV1CliWhoamiApiView.__name__)
    resources = to_snake_case(ApiV1CliResourcesApiView.__name__)
    validate = to_snake_case(ApiV1CliValidateApiView.__name__)


urlpatterns = [
    path("apply/", ApiV1CliApplyApiView.as_view(), name=ApiV1CliReverseViews.apply),
    path("validate/", ApiV1CliValidateApiView.as_view(), name=ApiV1CliReverseViews.validate),
    path("prompt/<str:name>/", ApiV1CliPromptApiView.as_view(), name=ApiV1CliReverseViews.prompt),
    path("prompt/config/<str:name>/", ApiV1CliPromptConfigApiView.as_view(), name=ApiV1CliReverseViews.chat_config),
    path("delete/<str:kind>/", ApiV1CliDeleteApiView.as_view(), name=ApiV1CliReverseViews.delete),
    path("deploy/<str:kind>/", ApiV1CliDeployApiView.as_view(), name=ApiV1CliReverseViews.deploy),
    path("undeploy/<str:kind>/", ApiV1CliUndeployApiView.as_view(), name=ApiV1CliReverseViews.undeploy),
    path("describe/<str:kind>/", ApiV1CliDescribeApiView.as_view(), name=ApiV1CliReverseViews.describe),
    path("get/<str:kind>/", ApiV1CliGetApiView.as_view(), name=ApiV1CliReverseViews.get),
    path("logs/<str:kind>/", ApiV1CliLogsApiView.as_view(), name=ApiV1CliReverseViews.logs),
    path("documents/<str:kind>/", ApiV1CliDocumentsApiView.as_view(), name=ApiV1CliReverseViews.documents),
    path("example-manifest/<str:kind>/", ApiV1CliManifestApiView.as_view(), name=ApiV1CliReverseViews.example_manifest),
    path("json-schema/<str:kind>/", ApiV1CliSchemaApiView.as_view(), name=ApiV1CliReverseViews.json_schema),
    # Legacy path, still requested without a trailing slash by smarter-vscode-yaml.
    # Redirect rather than route to the view, which derives its command from the url.
    re_path(
        r"^schema/(?P<kind>[^/]+)/?$",
        RedirectView.as_view(
            pattern_name=ApiV1CliReverseViews.namespace + ApiV1CliReverseViews.json_schema,
            permanent=True,
            query_string=True,
        ),
    ),
    path("status/", ApiV1CliStatusApiView.as_view(), name=ApiV1CliReverseViews.status),
    path("version/", ApiV1CliVersionApiView.as_view(), name=ApiV1CliReverseViews.version),
    path("whoami/", ApiV1CliWhoamiApiView.as_view(), name=ApiV1CliReverseViews.whoami),
    path("resources/", ApiV1CliResourcesApiView.as_view(), name=ApiV1CliReverseViews.resources),
]
