"""
Render manifest templates, whose content depends on the platform to which they are applied.

A manifest template is a file with the extension ``.yaml.tpl`` that contains the placeholders of
:class:`string.Template`. The placeholders are replaced by values from ``smarter_settings``. For example, a built-in
manifest can refer to the platform's own MCPServer without a hard-coded host.
"""

from string import Template
from urllib.parse import urlparse

from smarter.common.conf import smarter_settings

TEMPLATE_EXTENSION = ".yaml.tpl"
"""The file extension of manifest templates."""


def manifest_template_values() -> dict[str, str]:
    """
    Return the values of the placeholders in manifest templates.

    - ``environment_platform_scheme``: the scheme of ``smarter_settings.environment_url``, i.e. ``https``, or ``http``
      in local development.
    - ``environment_platform_domain``: the domain of the platform, e.g. ``alpha.platform.example.com``, or
      ``localhost:9357`` in local development.
    - ``app_appbuilder_provider`` and ``app_appbuilder_model``: the LLM that is configured for App Builder.

    :returns: The values, keyed by placeholder.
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
    Replace the placeholders of a manifest template with :func:`manifest_template_values`.

    :param template: The text of the template.
    :returns: The text of the manifest.
    :raises KeyError: If the template contains an unknown placeholder.
    """
    return Template(template).substitute(manifest_template_values())


__all__ = ["TEMPLATE_EXTENSION", "manifest_template_values", "render_manifest_template"]
