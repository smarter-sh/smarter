"""
Base classes for groups of related constants, such as the kinds of a manifest.

Smarter compares many values with JSON, YAML and HTTP requests, in which they are plain strings. A group of constants
whose members are plain strings needs no conversion there, unlike the members of Python's :class:`enum.Enum`. The base
classes add the methods that validation and error messages need: ``all()``, the list of permitted values, and
``list_all()``, the same as text.

- :class:`SmarterEnumAbstract` is the base class to use. It is defined in the `smarter-types
  <https://docs.smarter-types.smarter.sh/>`__ package, which the platform shares with its Python SDK, and is re-exported
  here.
- :class:`SmarterEnum` is a simpler base class with the same two methods.
- :class:`SmarterResourceOwnershipFilterEnum` contains the filters of the resource lists.
"""

from smarter_types import SmarterEnumAbstract


class SmarterEnum:
    """
    A base class for a group of string constants.

    Subclasses declare the constants as class attributes, whose names must be in upper case. Other attributes are
    ignored.

    .. code-block:: python

        class Color(SmarterEnum):
            RED = "red"
            BLUE = "blue"

        Color.all()  # ["red", "blue"]
        Color.list_all()  # "red, blue"
    """

    @classmethod
    def all(cls) -> list[str]:
        """
        Return the values of the constants, in the order of their declaration, e.g. to validate user input.

        :returns: The values. Constants that are inherited from another class aren't included.
        """
        return [
            value
            for name, value in cls.__dict__.items()
            if not name.startswith("_") and name.isupper() and isinstance(value, str)
        ]

    @classmethod
    def list_all(cls) -> str:
        """
        Return the values as text, for error messages and descriptions.

        :returns: The values, separated by commas, e.g. ``"red, blue"``.
        """
        return ", ".join(cls.all())

    def __str__(self) -> str:
        """
        Return the value of a member, for subclasses that also inherit from :class:`enum.Enum`.

        :returns: The ``value`` attribute as a string, or the default representation if there is none.
        """
        return str(self.value) if hasattr(self, "value") else super().__str__()  # type: ignore


class SmarterResourceOwnershipFilterEnum:
    """
    The filters that select which resources a list shows, by their owner.

    A user can read their own resources, and those that others share with them. The value is the last segment of the url
    of a resource list's api, and is passed to the ``get_queryset()`` method of
    :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView`.
    """

    OWNED = "owned"
    """The resources that belong to the user."""

    SHARED = "shared"
    """The resources of other users that the user can read."""

    ALL = "all"
    """Both of these groups."""


__all__ = ["SmarterEnum", "SmarterEnumAbstract", "SmarterResourceOwnershipFilterEnum"]
