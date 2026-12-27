"""Enumerations for Smarter manifests (SAM) and for the responses of the cli api."""

from typing import Literal

from smarter.common.enum import SmarterEnumAbstract

from .exceptions import SAMException

SAMSharing = Literal["private", "shared"]
"""
The visibility of a resource, from ``spec.sharing`` of its manifest.

A ``private`` resource is visible only to its owner. A ``shared`` resource is also visible to the members of the owner's
account, and to the accounts with which that account shares its resources.
"""


class SAMEnumException(SAMException):
    """Base exception of the manifest enumerations."""

    @property
    def get_formatted_err_message(self) -> str:
        """The prefix of the error message."""
        return "Smarter API Manifest Enumeration Error"


###############################################################################
# Smarter API Manifest Enumerations
###############################################################################


class SAMDataFormats(SmarterEnumAbstract):
    """The data formats of a manifest."""

    #: JSON.
    JSON = "json"
    #: YAML.
    YAML = "yaml"
    #: An unsupported format.
    UNKNOWN = "unknown"


class SAMSpecificationKeyOptions(SmarterEnumAbstract):
    """The options of a key in a manifest's specification."""

    #: The key must be present.
    REQUIRED = "required"
    #: The key may be omitted.
    OPTIONAL = "optional"
    #: The platform sets the key, e.g. ``status``.
    READONLY = "readonly"


class SAMKeys(SmarterEnumAbstract):
    """The top-level keys of a manifest."""

    #: The version of the manifest format, e.g. ``smarter.sh/v1``.
    APIVERSION = "apiVersion"
    #: The kind of resource, e.g. ``LLMClient``.
    KIND = "kind"
    #: The name, description, version, tags and annotations of the resource.
    METADATA = "metadata"
    #: The desired configuration of the resource.
    SPEC = "spec"
    #: The current state of the resource, which is read-only.
    STATUS = "status"


class SAMMetadataKeys(SmarterEnumAbstract):
    """The keys of a manifest's ``metadata``."""

    #: The author of the resource.
    AUTHOR = "author"
    #: The name of the resource, in snake case.
    NAME = "name"
    #: A description of the resource.
    DESCRIPTION = "description"
    #: The semantic version of the resource, e.g. ``1.0.0``.
    VERSION = "version"
    #: Keywords by which the resource can be found.
    TAGS = "tags"
    #: Arbitrary key-value pairs.
    ANNOTATIONS = "annotations"


###############################################################################
# Smarter API cli response Enumerations
###############################################################################
class SCLIResponseGet(SmarterEnumAbstract):
    """The keys of the ``data`` of a response to the cli command ``get``."""

    #: The parameters of the command.
    KWARGS = "kwargs"
    #: The resources, with the keys of :class:`SCLIResponseGetData`.
    DATA = "data"


class SCLIResponseGetData(SmarterEnumAbstract):
    """The keys of the resources in a response to the cli command ``get``."""

    #: The column titles.
    TITLES = "titles"
    #: The resources, one item per row.
    ITEMS = "items"
