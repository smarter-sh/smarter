"""
Limit a class to a single instance.

:class:`Singleton` is a metaclass for objects that are expensive to create, or whose state the entire process shares,
such as a connection. For a value that a function computes, :func:`functools.cache` is simpler.
"""


class Singleton(type):
    """
    Metaclass for a class that has only one instance per process.

    The first call of the class creates the instance, and all later calls return it.

    .. code-block:: python

        class Registry(metaclass=Singleton):
            def __init__(self, name: str = "default"):
                self.name = name

        Registry("first") is Registry("second")  # True
        Registry("second").name                  # "first"

    As the example shows, the arguments of later calls are ignored. Each subclass has an instance of its own.

    The creation isn't synchronized. If several threads make the first call at the same time, more than one instance can
    be created.
    """

    _instances: dict[type, object] = {}
    """The instances, by class."""

    def __call__(cls, *args, **kwargs):
        """
        Return the instance of the class, and create it on the first call.

        :param args: Positional arguments for the constructor, which are used only on the first call.
        :param kwargs: Keyword arguments for the constructor, which are used only on the first call.
        :returns: The instance.
        """
        if cls not in cls._instances:
            cls._instances[cls] = super().__call__(*args, **kwargs)
        return cls._instances[cls]


__all__ = [
    "Singleton",
]
