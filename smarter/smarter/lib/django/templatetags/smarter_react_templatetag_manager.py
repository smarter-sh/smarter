"""
Loads the Vite manifest of a React app, and determines the assets that a Django template must include.

Each React app that is rendered by a Django template has one instance of :class:`SmarterReactTemplateTagManager`, whose
:attr:`~SmarterReactTemplateTagManager.reactapp_build_assets` attribute is returned by the app's template tag. The
manifest is validated with :class:`~smarter.lib.django.templatetags.smarter_react_contract.ViteManifest`.

**Usage in a template**::

    {% load react_llmclient_deployment %}
    {% llmclient_deployment_react_assets as assets %}
    {% for css_file in assets.css %}
        <link class="smarter" rel="stylesheet" href="{% static 'react/@smarter/llmclient-deployment/' %}{{ css_file }}">
    {% endfor %}

**Example of a manifest.json file**::

    {
        "_rolldown-runtime.js": {
            "file": "assets/rolldown-runtime.js",
            "name": "rolldown-runtime"
        },
        "_xterm-TdnZ7DQy.css": {
            "file": "assets/xterm-TdnZ7DQy.css",
            "src": "_xterm-TdnZ7DQy.css"
        },
        "_xterm.js": {
            "file": "assets/xterm.js",
            "name": "xterm",
            "imports": [
                "_rolldown-runtime.js"
            ],
            "css": [
                "assets/xterm-TdnZ7DQy.css"
            ]
        },
        "index.html": {
            "file": "assets/index.js",
            "name": "index",
            "src": "index.html",
            "isEntry": true,
            "imports": [
                "_rolldown-runtime.js",
                "_xterm.js"
            ],
            "css": [
                "assets/index-DvLY75bJ.css"
            ]
        }
    }
"""

import os
from functools import cached_property
from typing import Optional

from django import template
from django.conf import settings
from pydantic import ValidationError

from smarter.common.exceptions import SmarterValueError
from smarter.common.mixins import SmarterHelperMixin
from smarter.lib import logging

from .smarter_react_contract import ReactAppAssets, ViteManifest

logger = logging.getSmarterLogger(__name__)

register = template.Library()


class SmarterReactTemplateTagManager(SmarterHelperMixin):
    """
    Loads the Vite manifest of a React app and provides its assets.

    Create one instance per app, at module level. The manifest and the assets are cached for the lifetime of the
    instance, so the server must be restarted after a new build is installed.

    :param app_name: The name of the React app.
    :param templatetag_name: The name of the template tag that returns the assets.
    """

    app_name: str
    templatetag_name: str
    entry_key: Optional[str]

    def __init__(self, app_name: str, templatetag_name: str):
        """
        Initialize the instance, and load the manifest.

        :param app_name: The name of the React app.
        :param templatetag_name: The name of the template tag that returns the assets.
        :raises SmarterValueError: If the manifest has no entry point.
        """
        super().__init__()
        self.app_name = app_name
        self.templatetag_name = templatetag_name
        self.entry_key = self.find_entry_key()
        logger.debug(
            "[%s] %s is registered to React app '%s'",
            id(self),
            self.templatetag_name,
            self.app_name,
        )

    @property
    def manifest_path(self) -> str:
        """
        The path of the app's ``manifest.json`` file in the static files directory.

        :returns: The path.
        """
        return os.path.join(settings.STATIC_ROOT, f"react/{self.app_name}/manifest.json")

    @cached_property
    def manifest(self) -> Optional[ViteManifest]:
        """
        The validated manifest of the app.

        If the file is missing or invalid, an error is logged and the value is None until the server restarts.

        :returns: The manifest, or None if it couldn't be loaded.
        """
        try:
            with open(self.manifest_path, encoding="utf-8") as f:
                content = f.read()
        except FileNotFoundError:
            logger.error(
                "manifest.json not found at expected path: %s. Ensure Vite build has been run and static files are collected.",
                self.manifest_path,
            )
            return None
        try:
            manifest = ViteManifest.model_validate_json(content)
        except ValidationError as e:
            logger.error(
                "failed to parse manifest.json at %s: %s. content: %s",
                self.manifest_path,
                e,
                content,
            )
            return None
        logger.debug(
            "loaded and cached manifest.json for %s: %s",
            self.app_name,
            logging.SmarterFormattedText.json(manifest.model_dump(mode="json", by_alias=True, exclude_defaults=True)),
        )
        return manifest

    def find_entry_key(self) -> Optional[str]:
        """
        Return the key of the manifest's entry point.

        :returns: The key, or None if the manifest couldn't be loaded.
        :raises SmarterValueError: If the manifest has no entry point.
        """
        if not self.manifest:
            return None
        entry_key = self.manifest.entry_key()
        if entry_key is None:
            raise SmarterValueError(f"No entry with 'isEntry' found in manifest.json for app '{self.app_name}'")
        return entry_key

    @cached_property
    def reactapp_build_assets(self) -> ReactAppAssets:
        """
        The JavaScript and CSS files of the entry point and all of its imports.

        They are in the order in which the page must include them.

        :returns: The assets. Both lists are empty if the manifest couldn't be loaded.
        """
        if not self.manifest or not self.entry_key:
            logger.error(
                "No manifest.json found for app '%s'. Cannot collect assets.",
                self.app_name,
            )
            return ReactAppAssets()

        assets = ReactAppAssets(
            js=self.manifest.collect_assets(key=self.entry_key, asset_type="js"),
            css=self.manifest.collect_assets(key=self.entry_key, asset_type="css"),
        )
        logger.debug(
            "[%s].reactapp_build_assets() caching build assets for React app %s: %s",
            id(self),
            self.app_name,
            logging.SmarterFormattedText.json(assets.model_dump(mode="json")),
        )
        return assets
