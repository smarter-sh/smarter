"""
Provides the constants of the Smarter api contract: its files, and the fixed values of the OpenAPI document.

The contract is a set of files that are generated from the platform's Pydantic models and committed beside this module,
so that a change to the api appears in a commit's diff, and the SDKs can copy it:

- ``sam/<Kind>.schema.json``: the JSON Schema of each SAM kind's manifests;
- ``sam/<Kind>.example.json``: an example manifest of each kind;
- ``openapi.json``: the OpenAPI document of the api.

``manage.py export_api_contract`` writes them. Every value here is fixed rather than read from the platform's settings,
because the committed files must be the same whichever platform generates them.
"""

import os

HERE = os.path.abspath(os.path.dirname(__file__))
"""The folder of this module, in which the contract's files are written."""

SAM_SCHEMA_DIR = os.path.join(HERE, "sam")
"""The folder of the SAM JSON Schemas, one ``<Kind>.schema.json`` per kind."""

SAM_SCHEMA_SUFFIX = ".schema.json"
"""The suffix of a SAM JSON Schema's file name, after its kind."""

SAM_EXAMPLE_SUFFIX = ".example.json"
"""The suffix of a SAM example manifest's file name, after its kind."""

SAM_EXAMPLE_HOST = "localhost"
"""The host of the in-process request that renders an example manifest, which every environment allows."""

OPENAPI_PATH = os.path.join(HERE, "openapi.json")
"""The OpenAPI document of the Smarter api, generated from :mod:`smarter.apps.backoffice.api.v1.contract.openapi`."""

OPENAPI_VERSION = "3.1.0"
"""The version of the OpenAPI Specification that the document follows.

Its schemas are JSON Schema 2020-12.
"""

JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
"""The dialect of the document's schemas, and of the SAM JSON Schemas."""

API_VERSION = "v1"
"""
The document's ``info.version``: the version of the api, not of the platform.

The platform's version changes with every release, which would make the committed document stale.
"""

DEFAULT_PLATFORM_URL = "https://platform.smarter.sh"
"""The default of the document's ``platform`` server variable.

Each Smarter installation has its own. The document is committed, and the SDKs copy it, so this
example is fixed, not the running platform's own url.
"""

PROJECT_DOCS_URL = "https://docs.smarter.sh"
"""The Smarter Project's documentation, which the document's description names.

Fixed, as :data:`DEFAULT_PLATFORM_URL` is, so that the committed document is the same on every platform.
"""

PROJECT_WEBSITE_URL = "https://smarter.sh"
"""The Smarter Project's website, the document's ``info.contact`` url.

Fixed, as :data:`PROJECT_DOCS_URL` is.
"""

LOCAL_PLATFORM_URL = "http://localhost:9357"
"""The platform of a local development environment."""
