"""
The name of the account REST API's first version, under which its URLs are registered.

Programs that manage the people of a platform call this API, for example a school's script that creates the users of a
new class. Such programs are updated rarely, so the version is part of every URL, as in ``/api/v1/accounts/users/``.
That makes it possible to publish an incompatible API as a new version beside this one, without breaking those programs.

:mod:`smarter.apps.core.account.api.v1.urls` uses ``namespace`` as its ``app_name``, which Django requires of a module
of URLs that is mounted with a namespace. The name isn't the one by which the URLs are looked up:
:mod:`smarter.apps.backoffice.api.v1.urls` mounts them with the account app's namespace, ``account``, instead.
"""

namespace = "v1"
