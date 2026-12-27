"""
Base classes and constants for enumerations.

:class:`SmarterEnumAbstract` is defined in the `smarter-types <https://docs.smarter-types.smarter.sh/>`__ package, which
the platform shares with its Python SDK, and is re-exported here.
"""

from smarter_types import SmarterEnumAbstract


class SmarterEnum:
    """Base class for groups of string constants, whose names are in upper case."""

    @classmethod
    def all(cls) -> list[str]:
        """Return the values of the class's own constants, without inherited ones."""
        return [
            value
            for name, value in cls.__dict__.items()
            if not name.startswith("_") and name.isupper() and isinstance(value, str)
        ]

    @classmethod
    def list_all(cls) -> str:
        """Return the values as a comma-separated string."""
        return ", ".join(cls.all())

    def __str__(self) -> str:
        return str(self.value) if hasattr(self, "value") else super().__str__()  # type: ignore


class SmarterResourceOwnershipFilterEnum:
    """The ownership filters of a resource list."""

    OWNED = "owned"
    SHARED = "shared"
    ALL = "all"


__all__ = ["SmarterEnum", "SmarterEnumAbstract", "SmarterResourceOwnershipFilterEnum"]
