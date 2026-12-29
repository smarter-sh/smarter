"""
Pydantic models of a Vite manifest and of the assets of a React app.

- :class:`ViteManifest` represents the ``manifest.json`` file that Vite generates for a React app.
- :class:`ReactAppAssets` contains the JavaScript and CSS files that a Django template must include for the app. It is
  the return value of each ``<app>_react_assets`` template tag.

They are used by
:class:`~smarter.lib.django.templatetags.smarter_react_templatetag_manager.SmarterReactTemplateTagManager`.

:class:`ViteManifestChunk` declares the documented fields, but permits additional ones, so that an upgrade of Vite or
Rolldown that adds fields doesn't prevent pages from being rendered. The ``_custom`` entry is specific to Smarter. The
``vite.config.ts`` file of each package adds it after the build (:class:`ReactAppBuildInfo`).
"""

from datetime import datetime
from typing import Literal, Optional

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    model_serializer,
    model_validator,
)

from smarter.lib.typing import SmarterDictType

ReactAssetType = Literal["js", "css"]
"""The type of an asset that a React app loads."""

BUILD_INFO_KEY = "_custom"
"""The key of the build information in ``manifest.json``."""


class ViteManifestChunk(BaseModel):
    """
    An entry of a Vite manifest, which describes a chunk or a static asset.

    See https://vite.dev/guide/backend-integration.

    **Example:**

    .. code-block:: text

        "index.html": {
            "file": "assets/index.js",
            "name": "index",
            "src": "index.html",
            "isEntry": true,
            "imports": ["_rolldown-runtime.js", "_xterm.js"],
            "css": ["assets/index-DvLY75bJ.css"]
        }
    """

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    file: str = Field(description="The output file of this chunk, relative to the app's static directory.")
    name: Optional[str] = Field(default=None, description="The chunk's name.")
    names: list[str] = Field(default_factory=list, description="The names of a static asset.")
    src: Optional[str] = Field(default=None, description="The chunk's source path.")
    is_entry: bool = Field(default=False, alias="isEntry", description="Whether this chunk is an entry point.")
    is_dynamic_entry: bool = Field(
        default=False, alias="isDynamicEntry", description="Whether this chunk is a dynamic entry point."
    )
    imports: list[str] = Field(default_factory=list, description="The manifest keys of statically imported chunks.")
    dynamic_imports: list[str] = Field(
        default_factory=list, alias="dynamicImports", description="The manifest keys of dynamically imported chunks."
    )
    css: list[str] = Field(default_factory=list, description="The CSS files that this chunk loads.")
    assets: list[str] = Field(default_factory=list, description="The other static files that this chunk references.")


class ReactAppBuildInfo(BaseModel):
    """
    The build information in the ``_custom`` entry of a manifest.

    **Example:**

    .. code-block:: text

        "_custom": {
            "buildTime": "2026-10-12T01:09:47.988Z",
            "version": "0.3.0",
            "buildEnv": "production"
        }
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    build_time: datetime = Field(alias="buildTime", description="When the app was built.")
    version: str = Field(description="The version of the app's npm package.")
    build_env: str = Field(alias="buildEnv", description="The build's NODE_ENV, e.g. production.")


class ViteManifest(BaseModel):
    """
    The Vite manifest of a React app.

    In the file, the build information is stored in the ``_custom`` entry, alongside the chunks. Validation moves it to
    :attr:`build_info`, and serialization restores it, so that ``model_dump(by_alias=True)`` returns the format of the
    file.

    See the example in :mod:`smarter.lib.django.templatetags.smarter_react_templatetag_manager`.
    """

    model_config = ConfigDict(extra="forbid")

    chunks: dict[str, ViteManifestChunk] = Field(description="The manifest's chunks, keyed by source path.")
    build_info: Optional[ReactAppBuildInfo] = Field(
        default=None, description="The ``_custom`` build information, if the package's vite.config.ts adds it."
    )

    @model_validator(mode="before")
    @classmethod
    def split_build_info(cls, data: object) -> object:
        """
        Separate the ``_custom`` entry of a manifest from its chunks.

        Data that already contains the ``chunks`` field is returned unchanged.

        :param data: The content of ``manifest.json``.
        :returns: The values of the model's fields.
        """
        if not isinstance(data, dict) or "chunks" in data:
            return data
        chunks = dict(data)
        build_info = chunks.pop(BUILD_INFO_KEY, None)
        fields = {"chunks": chunks, "build_info": build_info}
        return fields

    @model_serializer(mode="wrap")
    def join_build_info(self, handler: SerializerFunctionWrapHandler) -> SmarterDictType:
        """
        Serialize the manifest in the format of ``manifest.json``.

        :param handler: Pydantic's default serializer.
        :returns: The chunks, keyed by source path, and the ``_custom`` entry.
        """
        data = handler(self)
        manifest = dict(data["chunks"])
        if data.get("build_info") is not None:
            manifest[BUILD_INFO_KEY] = data["build_info"]
        return manifest

    def __bool__(self) -> bool:
        """
        Return whether the manifest contains any chunks.

        :returns: True if there is at least one chunk.
        """
        return bool(self.chunks)

    def entry_key(self) -> Optional[str]:
        """
        Return the key of the entry point, which is the first chunk with ``"isEntry": true``.

        :returns: The key, or None if the manifest has no entry point.
        """
        for key, chunk in self.chunks.items():
            if chunk.is_entry:
                return key
        return None

    def collect_assets(self, key: str, asset_type: ReactAssetType, seen: Optional[set[str]] = None) -> list[str]:
        """
        Return the JavaScript or CSS files of a chunk and of all chunks that it statically imports.

        The files of the chunk itself come first, followed by those of its imports in depth-first order. Each chunk is
        visited only once, so circular imports are supported.

        :param key: The key of the chunk.
        :param asset_type: ``"js"`` or ``"css"``.
        :param seen: The keys that have already been visited, for recursive calls.
        :returns: The paths of the files, relative to the static directory of the app.
        """
        if seen is None:
            seen = set()
        if key in seen or key not in self.chunks:
            return []
        seen.add(key)

        chunk = self.chunks[key]
        if asset_type == "js":
            assets = [chunk.file]
        else:
            assets = list(chunk.css)
        for imported_key in chunk.imports:
            imported_assets = self.collect_assets(key=imported_key, asset_type=asset_type, seen=seen)
            assets.extend(imported_assets)
        return assets


class ReactAppAssets(BaseModel):
    """
    The JavaScript and CSS files of a React app, in the order in which a template must include them.

    **Example:**

    .. code-block:: json

        {
            "js": [
                "assets/index-CZK_Bxxh.js",
                "assets/rolldown-runtime-B3igc2qu.js",
                "assets/xterm-D5XSfLrr.js"
            ],
            "css": [
                "assets/index-58MXwt-L.css",
                "assets/xterm-kHJ-D0s7.css"
            ]
        }
    """

    model_config = ConfigDict(extra="forbid")

    js: list[str] = Field(default_factory=list, description="The JS files, the entry point's first.")
    css: list[str] = Field(default_factory=list, description="The CSS files, the entry point's first.")
