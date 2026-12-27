"""
The controller: the base class for kinds of manifest that several Python classes implement.

Most kinds need only a broker. The plugins need one more step, because seven kinds, such as ``SqlPlugin`` and
``StaticPlugin``, share one model of metadata but behave differently. A controller chooses the class that handles a
given manifest: :class:`AbstractController` defines its interface, and
:class:`~smarter.apps.backoffice.llmtool.manifest.controller.PluginController` implements it for the plugins.
"""

import abc
from collections.abc import Mapping
from typing import Any, Optional

from smarter.apps.core.account.mixins import AccountMixin
from smarter.apps.core.account.models.user_profile import UserProfile

from .models import AbstractSAMBase


class AbstractController(abc.ABC, AccountMixin):
    """
    The base class of an object that maps a manifest to the instance of the Python class that handles its kind.

    Create a subclass's instance for one resource of one user. It provides three related objects:

    - :attr:`manifest`: the resource's manifest, as a Pydantic model.
    - :attr:`map`: the class that handles each kind of manifest.
    - :attr:`obj`: an instance of the class that :attr:`map` gives for the manifest's kind.

    The account, user and user profile come from :class:`~smarter.apps.core.account.mixins.AccountMixin`, and are those
    of the resource's owner. A subclass that does not implement all three properties cannot be instantiated.

    For example, a subclass for the plugins is used like this:

    .. code-block:: python

        user_profile = UserProfile.get_cached_object(user=user)
        controller = PluginController(user_profile, manifest=manifest)
        plugin = controller.obj
    """

    def __init__(self, user_profile: UserProfile, *args: Any, **kwargs: Any) -> None:
        """
        Initialize the controller for a resource's owner.

        ``AccountMixin`` is initialized once, with the owner's account and user from the cache, so that no query is
        needed.

        :param user_profile: The user profile that owns the controlled resource.
        :param args: Passed to :class:`~smarter.apps.core.account.mixins.AccountMixin`.
        :param kwargs: Passed to :class:`~smarter.apps.core.account.mixins.AccountMixin`, e.g. ``request``.
        """
        # One AccountMixin initialization. (abc.ABC has no __init__, so super() is AccountMixin.)
        # It used to run twice: once without the user profile, and then again with it, which
        # resets and resolves everything the first run did. The cached accessors read the
        # profile's account and user from the cache rather than with a query.
        super().__init__(
            *args,
            account=user_profile.cached_account,
            user=user_profile.cached_user,
            user_profile=user_profile,
            **kwargs,
        )

    ###########################################################################
    # Abstract property implementations
    ###########################################################################
    @property
    @abc.abstractmethod
    def manifest(self) -> Optional[AbstractSAMBase]:
        """The resource's manifest, or None if the resource has none yet."""
        raise NotImplementedError

    @property
    @abc.abstractmethod
    def map(self) -> Mapping[str, Any]:
        """The class that handles each kind of manifest, by kind."""
        raise NotImplementedError

    @property
    @abc.abstractmethod
    def obj(self) -> Any:
        """The object that handles the manifest, an instance of the class that :attr:`map` gives for its kind."""
        raise NotImplementedError
