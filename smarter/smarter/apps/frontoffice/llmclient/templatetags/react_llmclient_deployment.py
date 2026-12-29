"""
The template tag that loads ``@smarter/llmclient-deployment``, the React app of a deployed LLMClient's page.

The template ``llmclient/endpoints.html`` displays the page at the url of a deployed LLMClient. This module also defines
the ids of its two elements that the app reads. The "Deployment" tab of the Prompt Engineer's Workbench displays the
same content with the package's component, and doesn't use this tag.
"""

from django import template

from smarter.lib.django.templatetags.smarter_react_contract import ReactAppAssets
from smarter.lib.django.templatetags.smarter_react_templatetag_manager import (
    SmarterReactTemplateTagManager,
)

register = template.Library()

DEPLOYMENT_ROOT_ID = "smarter-llmclient-deployment-root"
"""The id of the element in which the app is rendered."""

DEPLOYMENT_DATA_ID = "smarter-llmclient-deployment-data"
"""The id of the ``json_script`` element with the page's data, an ``LLMClientDeploymentPage``."""


templatetag_manager = SmarterReactTemplateTagManager(
    app_name="@smarter/llmclient-deployment", templatetag_name=__name__
)
"""The manager that reads the app's Vite manifest, ``static/react/@smarter/llmclient-deployment/manifest.json``."""


@register.simple_tag
def llmclient_deployment_react_assets() -> ReactAppAssets:
    """
    Return the JavaScript and CSS files of the app, for the template's ``<script>`` and ``<link>`` elements.

    :returns: The files. Both lists are empty if the app's manifest couldn't be loaded.
    """
    return templatetag_manager.reactapp_build_assets
