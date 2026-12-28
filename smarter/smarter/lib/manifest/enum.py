"""
The keys of a Smarter manifest, and of the responses that the cli api returns for one.

A manifest is a YAML document that describes a resource. Its top-level keys are the same for all kinds:

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: Secret
    metadata:
      name: my_secret
      description: An example.
      version: 1.0.0
    spec:
      ...
    status:
      ...

The brokers, which convert manifests to Django models and back, refer to the keys with these enumerations and not as
text, so that a misspelled key is detected before the code runs. Use ``.value`` where the key itself is needed:

.. code-block:: python

    data = {SAMKeys.KIND.value: "Secret", SAMKeys.METADATA.value: {SAMMetadataKeys.NAME.value: "my_secret"}}
"""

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
    """
    Raised for an invalid value of one of the enumerations in this module.

    Its message begins with ``Smarter API Manifest Enumeration Error``. No code in the platform currently raises it.
    """

    @property
    def get_formatted_err_message(self) -> str:
        """The text that precedes the message."""
        return "Smarter API Manifest Enumeration Error"


###############################################################################
# Smarter API Manifest Enumerations
###############################################################################


class SAMDataFormats(SmarterEnumAbstract):
    """
    The formats in which a manifest can be written.

    :mod:`smarter.lib.manifest.parsing` accepts both formats without being told which one it is, because every JSON
    document is also a YAML document.
    """

    JSON = "json"
    """JSON."""
    YAML = "yaml"
    """YAML."""
    UNKNOWN = "unknown"
    """An unsupported format."""


class SAMSpecificationKeyOptions(SmarterEnumAbstract):
    """
    Whether a key of a manifest must, may or can't be set by the user.

    A read-only key, such as those of ``status``, is set by Smarter.
    """

    REQUIRED = "required"
    """The key must be present."""
    OPTIONAL = "optional"
    """The key may be omitted."""
    READONLY = "readonly"
    """The platform sets the key, e.g. ``status``."""


class SAMKeys(SmarterEnumAbstract):
    """
    The top-level keys of a manifest, which are the same for all kinds of resources.

    The user writes all of them except ``status``, which the platform adds to the output of ``smarter describe``.
    """

    APIVERSION = "apiVersion"
    """The version of the manifest format, e.g. ``smarter.sh/v1``."""
    KIND = "kind"
    """The kind of resource, e.g. ``LLMClient``."""
    METADATA = "metadata"
    """The name, description, version, tags and annotations of the resource."""
    SPEC = "spec"
    """The desired configuration of the resource."""
    STATUS = "status"
    """The current state of the resource, which is read-only."""


class SAMMetadataKeys(SmarterEnumAbstract):
    """
    The keys of ``metadata``, which identify and describe a resource and are the same for all kinds.

    Use the members instead of string literals to read the metadata of a manifest, e.g.
    ``metadata.get(SAMMetadataKeys.NAME.value)``.
    """

    AUTHOR = "author"
    """The author of the resource."""
    NAME = "name"
    """The name of the resource, in snake case."""
    DESCRIPTION = "description"
    """A description of the resource."""
    VERSION = "version"
    """The semantic version of the resource, e.g. ``1.0.0``."""
    TAGS = "tags"
    """Keywords by which the resource can be found."""
    ANNOTATIONS = "annotations"
    """Arbitrary key-value pairs."""


###############################################################################
# Smarter API cli response Enumerations
###############################################################################
class SCLIResponseGet(SmarterEnumAbstract):
    """
    The keys of the ``data`` in a response to ``smarter get``, which lists the resources of a kind.

    .. code-block:: json

        {
          "kwargs": {},
          "data": {
            "titles": [{"name": "name", "type": "CharField"}],
            "items": [{"name": "my_secret"}]
          }
        }
    """

    KWARGS = "kwargs"
    """The parameters of the command."""
    DATA = "data"
    """The resources, with the keys of :class:`SCLIResponseGetData`."""


class SCLIResponseGetData(SmarterEnumAbstract):
    """
    The keys of the table of resources in a response to ``smarter get``.

    The cli prints the titles as the header of a table, and the items as its rows.
    """

    TITLES = "titles"
    """The column titles."""
    ITEMS = "items"
    """The resources, one item per row."""
