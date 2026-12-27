"""The versions of the Smarter api."""

VERSION_PREFIX = "smarter.sh"


class SmarterApiVersions:
    """The versions of the Smarter api, as they are written in a manifest's ``apiVersion``."""

    V0 = f"{VERSION_PREFIX}/v0"
    V1 = f"{VERSION_PREFIX}/v1"

    @classmethod
    def all(cls):
        """
        Return every version.

        :returns: The versions, e.g. ``["smarter.sh/v0", "smarter.sh/v1"]``.
        """
        return [value for name, value in vars(SmarterApiVersions).items() if name.isupper() and isinstance(value, str)]
