"""
The versions of the Smarter api, which a manifest declares in its ``apiVersion`` field.

The version tells the platform how to interpret the rest of the manifest. If the format of manifests ever changes in an
incompatible way, the change gets a new version, and manifests that declare the old one continue to work. Every manifest
begins with it:

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: LLMClient

The responses of the api contain the same value, in the ``api`` field of
:mod:`smarter.apps.core.journal.contract.models`.
"""

VERSION_PREFIX = "smarter.sh"
"""The namespace of the versions.

As in Kubernetes, it distinguishes the manifests of Smarter from those of other systems.
"""


class SmarterApiVersions:
    """
    The values that are permitted in a manifest's ``apiVersion``.

    .. code-block:: python

        SmarterApiVersions.V1  # "smarter.sh/v1"
        SmarterApiVersions.all()  # ["smarter.sh/v0", "smarter.sh/v1"]
    """

    V0 = f"{VERSION_PREFIX}/v0"
    """Version 0, which a manifest can declare, but which nothing in the platform produces."""

    V1 = f"{VERSION_PREFIX}/v1"
    """The current version, which manifests should declare."""

    @classmethod
    def all(cls):
        """
        Return every version, from the oldest to the newest, to validate the ``apiVersion`` of a manifest.

        :returns: The versions, ``["smarter.sh/v0", "smarter.sh/v1"]``.
        """
        return [value for name, value in vars(SmarterApiVersions).items() if name.isupper() and isinstance(value, str)]
