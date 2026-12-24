"""
Manifest templates: built-in manifests that name the platform that applies them.

A manifest template is a ``*.yaml.tpl`` file, and a :class:`string.Template` string, whose
placeholders are filled in from ``smarter_settings`` when it is applied. A built-in resource
can so reach the platform it runs on, e.g. the MCPServer's public endpoint, or the Stackademy
test api, at ``https://alpha.platform.example.com`` in one environment, and at
``http://localhost:9357`` in local development, rather than at a hard-coded host.
"""

from string import Template
from urllib.parse import urlparse

from smarter.common.conf import smarter_settings

TEMPLATE_EXTENSION = ".yaml.tpl"
"""The extension of a manifest template."""


def manifest_template_values() -> dict[str, str]:
    """
    Return the values that fill in the manifest templates, ``*.yaml.tpl``.

    - ``environment_platform_scheme``: ``https``, or ``http`` in local development, from
      ``smarter_settings.environment_url``.
    - ``environment_platform_domain``: ``smarter_settings.environment_platform_domain``,
      e.g. ``alpha.platform.example.com``, or ``localhost:9357`` in local development.
    - ``app_appbuilder_provider`` and ``app_appbuilder_model``: the LLM that the operator chose for App Builder.

    :returns: The values, by placeholder name.
    """
    scheme = urlparse(str(smarter_settings.environment_url)).scheme
    if not scheme:
        scheme = "https"
    values = {
        "environment_platform_scheme": scheme,
        "environment_platform_domain": str(smarter_settings.environment_platform_domain),
        "app_appbuilder_provider": smarter_settings.app_appbuilder_provider,
        "app_appbuilder_model": smarter_settings.app_appbuilder_model,
    }
    return values


def render_manifest_template(template: str) -> str:
    """
    Fill in a manifest template with :func:`manifest_template_values`.

    :param template: The template.
    :returns: The manifest.
    :raises KeyError: If the template names a placeholder that has no value.
    """
    return Template(template).substitute(manifest_template_values())


__all__ = ["TEMPLATE_EXTENSION", "manifest_template_values", "render_manifest_template"]
