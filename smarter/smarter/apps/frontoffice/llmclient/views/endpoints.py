"""
The page that a browser displays at the endpoints of a deployed LLMClient.

The endpoints of a deployed LLMClient, such as ``/config/`` and ``/prompt/``, are APIs that only accept ``POST``. A
person who opens one of them in a browser would receive an error. :func:`browser_friendly` wraps the API views, so that
a browser instead receives a page that explains the LLMClient: its url, the curl commands that call it, the ways to add
its chat to a web site, and its manifest. The page is served only while the ``llmclient_enable_endpoints_page`` waffle
switch is active.

The "Deployment" tab of the Prompt Engineer's Workbench displays the same content, regardless of the switch:
:class:`smarter.apps.backoffice.prompt.views.detailviews.prompt_deployment_view.LLMClientDeploymentView`. Both use
:func:`deployment_page` to build the data, whose contract is
:mod:`smarter.apps.frontoffice.llmclient.views.deployment_contract`, and the ``@smarter/llmclient-deployment`` React
package to display it.

:mod:`smarter.urls.llmclients` serves the page at the default hosts of the LLMClients, and :mod:`smarter.urls.console`
at their custom domains.
"""

from functools import wraps
from typing import Callable, Optional
from urllib.parse import urljoin

import yaml
from cache_results import cache_results
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import render

from smarter.apps.backoffice.prompt.contract.models import (
    PromptChatApiConfigRequest,
    PromptChatApiMessage,
    PromptChatApiPromptRequest,
    PromptChatApiPromptResponse,
    PromptChatApiPromptResult,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.const import (
    MANIFEST_KIND,
)
from smarter.apps.frontoffice.llmclient.manifest.models.llmclient.model import (
    SAMLLMClient,
)
from smarter.apps.frontoffice.llmclient.models import (
    LLMClient,
    get_cached_llmclient_by_request,
)
from smarter.apps.frontoffice.llmclient.templatetags.react_llmclient_deployment import (
    DEPLOYMENT_DATA_ID,
    DEPLOYMENT_ROOT_ID,
)
from smarter.common.conf import smarter_settings
from smarter.common.utils import mask_url_query
from smarter.lib import logging
from smarter.lib.django import waffle
from smarter.lib.django.http.shortcuts import SmarterHttpResponseNotFound
from smarter.lib.django.shortcuts import reverse
from smarter.lib.django.views import SmarterWebHtmlView
from smarter.lib.openai.enum import OpenAIMessageKeys
from smarter.lib.typing import required

from .deployment_contract import (
    DeploymentLinks,
    DeploymentLLMClient,
    DeploymentSnippets,
    LLMClientDeploymentPage,
)

logger = logging.getSmarterLogger(__name__, any_switches=[waffle.SmarterWaffleSwitches.LLM_CLIENT_LOGGING])

EXAMPLE_PROMPT = "hello world"
"""The prompt in the page's example ``/prompt/`` command, for an LLMClient that has no example prompts."""

SESSION_KEY_PLACEHOLDER = "<SESSION-KEY>"
"""The placeholder in the page's commands for the key of a chat session, which the configuration API returns."""

EXAMPLE_RESPONSE_CONTENT = (
    "## The LLM's answer\n\nIn **Markdown**: headings, lists, `code`, tables and [links](https://smarter.sh)."
)
"""The content of the assistant's message in the page's example ``/prompt/`` response."""

EMBED_SCRIPT_URL = "https://cdn.jsdelivr.net/npm/@smarter.sh/ui-chat@1/dist/embed.js"
"""
The url of Smarter Chat's embed script on jsDelivr, which the page's HTML snippet loads.

``@1`` selects the latest 1.x release of ``@smarter.sh/ui-chat``, which smarter-sh/smarter-console publishes with its
own version. The 0.x releases were published from this repository.
"""

ALLOWED_ORIGINS_YAML = """spec:
  config:
    prompt:
      allowedOrigins:
        - https://www.example.com"""
"""The part of an LLMClient's manifest that allows the pages of another web site to call it."""

DRUPAL_INSTALL_COMMANDS = """composer config repositories.smarter-drupal vcs https://github.com/smarter-sh/smarter-drupal
composer require smarter-sh/smarter-drupal
drush pm:install smarter_chat"""
"""The commands that install Smarter Chat for Drupal."""

NPM_INSTALL_COMMAND = "npm install @smarter.sh/ui-chat"
"""The command that installs Smarter Chat's npm package."""

API_KEY_YAML = """spec:
  apiKey: <API-KEY-NAME>"""
"""The part of an LLMClient's manifest that attaches an API key to it, by the key's name."""

SWITCH_COMMAND = "python manage.py waffle_switch llmclient_enable_endpoints_page off"
"""The command that turns off the page at the urls of deployed LLMClients, which the page shows to administrators."""

LOGO_PATH = "images/logo/smarter-crop.png"
"""The path of the logo of The Smarter Project on the platform's CDN."""

BROWSER_METHODS = ("GET", "HEAD")
"""The HTTP methods for which :func:`browser_friendly` returns the page."""

MANIFEST_PII_EXCLUDE = {"status": {"username"}}
"""The fields that :func:`manifest_yaml` omits because they contain personal information: the owner's username."""

MANIFEST_CACHE_TIMEOUT = 600
"""The time in seconds for which :func:`cached_manifest_yaml` caches a manifest."""


def example_prompt(llmclient: LLMClient) -> str:
    """
    Return the prompt for the page's example ``/prompt/`` command.

    :param llmclient: The LLMClient.
    :returns: The first example prompt of the LLMClient that isn't empty, or :data:`EXAMPLE_PROMPT` if it has none.
    """
    for prompt in llmclient.app_example_prompts or []:
        if isinstance(prompt, str) and prompt.strip():
            return prompt.strip()
    return EXAMPLE_PROMPT


def curl_command(url: str, body: str = "", authenticated: bool = False) -> str:
    """
    Return a curl command that sends a ``POST`` request to an endpoint of a deployed LLMClient, one option per line.

    :param url: The url of the endpoint.
    :param body: The JSON body, or an empty string for none. It is quoted for a POSIX shell.
    :param authenticated: Whether to include the header for an API key, which an LLMClient that has API keys requires.
    :returns: The command.
    """
    lines = [f"curl -X POST {url}", '-H "Content-Type: application/json"']
    if authenticated:
        lines.append('-H "Authorization: Token <YOUR-API-KEY>"')
    if body:
        quoted = body.replace("'", "'\\''")
        lines.append(f"-d '{quoted}'")
    return " \\\n  ".join(lines)


def example_response() -> str:
    """
    Return an example of the ``/prompt/`` endpoint's response, abbreviated to its status and the assistant's message.

    It is built with the models of the chat API's contract, so that it always matches the actual response.

    :returns: The response, as indented JSON.
    """
    response = PromptChatApiPromptResponse(
        api="smarter.sh/v1",
        data=PromptChatApiPromptResult(
            status=200,
            messages=[
                PromptChatApiMessage(role=OpenAIMessageKeys.ASSISTANT_MESSAGE_KEY, content=EXAMPLE_RESPONSE_CONTENT)
            ],
        ),
    )
    return response.model_dump_json(indent=2, exclude_none=True, include={"api": True, "data": {"status", "messages"}})


def embed_html(url: str, authenticated: bool = False) -> str:
    """
    Return the HTML that adds the LLMClient's chat to any web page, with Smarter Chat's embed script.

    :param url: The LLMClient's url, without a trailing slash.
    :param authenticated: Whether to include the attribute for an API key, which an LLMClient that has API keys
        requires.
    :returns: The ``<script>`` element.
    """
    lines = [f'<script src="{EMBED_SCRIPT_URL}"', f'  data-chatbot="{url}/"']
    if authenticated:
        lines.append('  data-api-key="<YOUR-API-KEY>"')
    return "\n".join(lines) + " async></script>"


def react_snippet(url: str, authenticated: bool = False) -> str:
    """
    Return the source code of a React component that displays the LLMClient's chat, with Smarter Chat's npm package.

    :param url: The LLMClient's url, without a trailing slash.
    :param authenticated: Whether to include the property for an API key, which an LLMClient that has API keys requires.
    :returns: The TypeScript source code.
    """
    api_key = "\n        apiKey={import.meta.env.VITE_SMARTER_API_KEY}" if authenticated else ""
    return (
        'import { SmarterChat } from "@smarter.sh/ui-chat";\n'
        'import "@smarter.sh/ui-chat/dist/ui-chat.css";\n'
        'import "katex/dist/katex.min.css";\n'
        "\n"
        "export default function Chat() {\n"
        "  return (\n"
        "    <div style={{ height: 600 }}>\n"
        "      <SmarterChat\n"
        f'        apiUrl="{url}/"{api_key}\n'
        "        showConsole={false}\n"
        "      />\n"
        "    </div>\n"
        "  );\n"
        "}"
    )


def llmclient_manifest(llmclient: LLMClient) -> SAMLLMClient:
    """
    Return the manifest of an LLMClient, as its broker builds it for ``smarter describe llmclient``.

    :param llmclient: The LLMClient.
    :returns: The manifest.
    :raises SAMLLMClientBrokerError: If the broker returns no manifest.
    """
    # pylint: disable=C0415
    from smarter.apps.frontoffice.llmclient.manifest.brokers.llmclient import (
        SAMLLMClientBroker,
        SAMLLMClientBrokerError,
    )

    broker = SAMLLMClientBroker(None, name=llmclient.name, kind=MANIFEST_KIND, user_profile=llmclient.user_profile)
    data = broker.django_orm_to_manifest_dict()
    if data is None:
        raise SAMLLMClientBrokerError(f"The manifest of {llmclient} could not be built.", thing=MANIFEST_KIND)
    return SAMLLMClient.model_validate(data)


class _ManifestDumper(yaml.SafeDumper):
    """A YAML dumper that writes multi-line strings, e.g. a system prompt, as literal blocks."""


def _represent_str(dumper: yaml.SafeDumper, value: str) -> yaml.ScalarNode:
    """
    Represent a string as YAML, as a literal block if it has more than one line.

    :param dumper: The dumper.
    :param value: The string.
    :returns: The YAML node.
    """
    style = "|" if "\n" in value else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", value, style=style)


_ManifestDumper.add_representer(str, _represent_str)


def manifest_yaml(manifest: SAMLLMClient) -> str:
    """
    Return a manifest as YAML, in the order of its model's fields, without :data:`MANIFEST_PII_EXCLUDE`.

    :param manifest: The manifest.
    :returns: The YAML.
    """
    data = manifest.model_dump(mode="json", exclude_none=True, exclude=MANIFEST_PII_EXCLUDE)
    return yaml.dump(data, Dumper=_ManifestDumper, sort_keys=False, allow_unicode=True, width=100)


@cache_results(timeout=MANIFEST_CACHE_TIMEOUT)
def cached_manifest_yaml(llmclient_id: int, updated_at: str) -> str:
    """
    Return the manifest of an LLMClient as YAML, from the cache if possible, since building it takes about a second.

    ``updated_at`` is part of the cache key, so a change to the LLMClient takes effect immediately. A change to a
    related resource, e.g. an added plugin, takes effect after :data:`MANIFEST_CACHE_TIMEOUT`. An exception isn't
    cached.

    :param llmclient_id: The LLMClient's primary key.
    :param updated_at: The LLMClient's ``updated_at``, in ISO 8601.
    :returns: The YAML.
    :raises SAMLLMClientBrokerError: If the broker returns no manifest.
    """
    return manifest_yaml(llmclient_manifest(LLMClient.objects.get(pk=llmclient_id)))


def create_api_key_command(account_number: str, llmclient_name: str) -> str:
    """
    Return the command with which a platform administrator creates an API key.

    :param account_number: The number of the LLMClient's account.
    :param llmclient_name: The LLMClient's name, for the description of the key.
    :returns: The command, one option per line.
    """
    return (
        "python manage.py create_api_key \\\n"
        f"  --account_number {account_number} \\\n"
        "  --username <YOUR-USERNAME> \\\n"
        f'  --description "{llmclient_name} in production"'
    )


def api_keys_url() -> str:
    """
    Return the url of the web console's API Keys page.

    The url is absolute, on the platform's domain, because the urlconf of a deployed LLMClient's own host contains none
    of the web console's urls.

    :returns: The url.
    """
    # pylint: disable=C0415
    from smarter.apps.core.drf.urls import AuthTokenReverseNames

    path = reverse(AuthTokenReverseNames.namespace, AuthTokenReverseNames.listview, urlconf=settings.ROOT_URLCONF)
    return urljoin(smarter_settings.environment_url, path)


def deployment_page(llmclient: LLMClient) -> LLMClientDeploymentPage:
    """
    Return the data of an LLMClient's deployment page: the LLMClient, its url, and the snippets that call it.

    For an LLMClient that isn't deployed, ``url`` is the url that it will have, and ``deployed`` is False. If the
    manifest can't be built, a warning is logged, and ``manifest_yaml`` is None.

    The mode is ``workbench``, without the owner and the API keys, which
    :class:`~smarter.apps.backoffice.prompt.views.detailviews.prompt_deployment_view.LLMClientDeploymentView` adds.
    :class:`LLMClientEndpointsView` uses the :meth:`~LLMClientDeploymentPage.public` version.

    :param llmclient: The LLMClient.
    :returns: The page.
    """
    deployed = bool(llmclient.deployed)
    base_url = (llmclient.url if deployed else llmclient.custom_url or llmclient.default_url).rstrip("/")
    authenticated = llmclient.is_authentication_required
    prompt = PromptChatApiPromptRequest(
        messages=[PromptChatApiMessage(role=OpenAIMessageKeys.USER_MESSAGE_KEY, content=example_prompt(llmclient))]
    )
    manifest: Optional[str] = None
    try:
        if llmclient.updated_at is None:
            raise ValueError("it has never been saved")
        manifest = cached_manifest_yaml(llmclient.pk, llmclient.updated_at.isoformat())
    # the page, without the manifest, rather than an error. pylint: disable=W0718
    except Exception as e:
        logger.warning("could not build the manifest of LLMClient %s: %s", llmclient.pk, type(e).__name__)
    return LLMClientDeploymentPage(
        mode="workbench",
        llmclient=DeploymentLLMClient(
            name=llmclient.name,
            app_name=llmclient.app_name or llmclient.name,
            example_prompts=[prompt for prompt in llmclient.app_example_prompts or [] if isinstance(prompt, str)],
            provider=llmclient.provider or None,
            model=llmclient.default_model or None,
            version=llmclient.version or None,
            url=base_url,
            workbench_url=llmclient.workbench_url,
        ),
        deployed=deployed,
        authenticated=authenticated,
        manifest_yaml=manifest,
        snippets=DeploymentSnippets(
            deploy_command=f"smarter deploy llmclient {llmclient.name}",
            deploy_commands=f"smarter apply -f {llmclient.name}.yaml\nsmarter deploy llmclient {llmclient.name}",
            config_command=curl_command(f"{base_url}/config/", authenticated=authenticated),
            prompt_command=curl_command(
                f"{base_url}/prompt/",
                body=prompt.model_dump_json(exclude_none=True),
                authenticated=authenticated,
            ),
            session_config_command=curl_command(
                f"{base_url}/config/",
                body=PromptChatApiConfigRequest(session_key=SESSION_KEY_PLACEHOLDER).model_dump_json(
                    exclude_defaults=True
                ),
                authenticated=authenticated,
            ),
            session_prompt_command=curl_command(
                f"{base_url}/prompt/",
                body=prompt.model_copy(update={"session_key": SESSION_KEY_PLACEHOLDER}).model_dump_json(
                    exclude_none=True
                ),
                authenticated=authenticated,
            ),
            example_response=example_response(),
            allowed_origins_yaml=ALLOWED_ORIGINS_YAML,
            api_key_yaml=API_KEY_YAML,
            drupal_install_commands=DRUPAL_INSTALL_COMMANDS,
            npm_install_command=NPM_INSTALL_COMMAND,
            embed_html=embed_html(base_url, authenticated=authenticated),
            embed_html_with_api_key=embed_html(base_url, authenticated=True),
            react_snippet=react_snippet(base_url, authenticated=authenticated),
            react_snippet_with_api_key=react_snippet(base_url, authenticated=True),
            create_api_key_command=create_api_key_command(
                required(llmclient.user_profile.account.account_number, "account.account_number"), llmclient.name
            ),
            switch_command=SWITCH_COMMAND,
        ),
        links=DeploymentLinks(
            api_keys_url=api_keys_url(),
            marketing_site_url=str(smarter_settings.platform_branding_marketing_site_url),
            docs_url=str(smarter_settings.platform_branding_docs_url).rstrip("/"),
            logo_url=urljoin(str(smarter_settings.platform_branding_cdn_url).rstrip("/"), LOGO_PATH),
            product_name=smarter_settings.platform_branding_product_name,
            product_description=smarter_settings.platform_branding_product_description,
        ),
    )


class LLMClientEndpointsView(SmarterWebHtmlView):
    """
    Display the page of the deployed LLMClient that serves the request's host.

    The page is the ``@smarter/llmclient-deployment`` React app in its public mode. Its data, the public version of
    :func:`deployment_page`, is embedded in the HTML as a ``json_script``, and contains neither the owner nor the API
    keys of the LLMClient.
    """

    template_path = "llmclient/endpoints.html"

    def get(self, request: HttpRequest, *args, **kwargs) -> HttpResponse:
        """
        Return the page of the LLMClient that serves the request's host.

        :param request: The request.
        :param args: The url's positional arguments.
        :param kwargs: The url's keyword arguments.
        :returns: The page, or a ``404`` response if no deployed LLMClient serves the host.
        """
        llmclient: Optional[LLMClient] = get_cached_llmclient_by_request(request=request)
        if llmclient is None or not llmclient.deployed:
            logger.debug(
                "no deployed LLMClient serves %s",
                mask_url_query(request.build_absolute_uri()),
            )
            return SmarterHttpResponseNotFound(request=request, error_message="LLMClient not found.")

        page = deployment_page(llmclient).public()
        logger.debug("endpoints page for %s", llmclient)
        context = {
            "deployment": page.to_json(),
            "deployment_root_id": DEPLOYMENT_ROOT_ID,
            "deployment_data_id": DEPLOYMENT_DATA_ID,
            "react_debug_mode": waffle.switch_is_active(waffle.SmarterWaffleSwitches.ENABLE_REACTAPP_DEBUG_MODE),
        }
        return render(request=request, template_name=self.template_path, context=context)


def browser_friendly(api_view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
    """
    Wrap an API view of a deployed LLMClient, so that a browser receives :class:`LLMClientEndpointsView` instead.

    A ``GET`` or ``HEAD`` request receives the page while the ``llmclient_enable_endpoints_page`` switch is active. All
    other requests are passed to the API view. The wrapper retains the attributes of the API view, e.g. ``csrf_exempt``.

    .. code-block:: python

        path("prompt/", browser_friendly(DefaultLLMClientApiView.as_view())),

    :param api_view: The API view, from ``as_view()``.
    :returns: The wrapped view.
    """
    endpoints_view = LLMClientEndpointsView.as_view()

    @wraps(api_view)
    def view(request: HttpRequest, *args, **kwargs) -> HttpResponseBase:
        """
        Return the endpoints page to a browser, while its switch is active, and the API view's response otherwise.

        :param request: The request.
        :param args: The API view's positional arguments.
        :param kwargs: The API view's keyword arguments.
        :returns: The response.
        """
        if request.method in BROWSER_METHODS and waffle.switch_is_active(
            waffle.SmarterWaffleSwitches.ENABLE_LLMCLIENT_ENDPOINTS_PAGE
        ):
            return endpoints_view(request, *args, **kwargs)
        return api_view(request, *args, **kwargs)

    return view
