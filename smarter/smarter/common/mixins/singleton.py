"""A metaclass for singletons."""


class Singleton(type):
    """
    A metaclass for classes that have a single instance.

    .. code-block:: python

        class MyClass(metaclass=Singleton):
            pass

        MyClass() is MyClass()  # True
    """

    _instances: dict[type, object] = {}

    def __call__(cls, *args, **kwargs):
        if cls not in cls._instances:
            cls._instances[cls] = super().__call__(*args, **kwargs)
        return cls._instances[cls]


__all__ = [
    "Singleton",
]
