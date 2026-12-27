"""
Check that the ``delete()`` of every kind's broker invalidates the caches that a deletion makes stale.

A receiver removes the deleted resource's own cached copies. The other caches, such as the console's list of a user's
plugins, are invalidated by the broker's ``cache_invalidations()``, which each ``delete()`` has to call itself.
"""

import inspect

from smarter.apps.core.platform.sam import registry
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.lib.unittest.base_classes import SmarterTestBase

NOT_CHECKED = {
    # an Account can't be deleted by manifest.
    SAMKinds.ACCOUNT.value,
    # the receivers of the User and UserProfile models invalidate the caches of a deleted user.
    SAMKinds.USER.value,
}


class TestDeleteInvalidatesCaches(SmarterTestBase):
    """Test the source of each registered broker's ``delete()``."""

    def test_every_broker(self):
        """Each ``delete()`` calls ``cache_invalidations()``, or ``delete_plugin()``, which calls it for a plugin."""
        kinds = set(registry.registered_kinds()) - NOT_CHECKED
        self.assertGreater(len(kinds), 20)
        for kind in sorted(kinds):
            broker_class = registry.get_broker(kind)
            assert broker_class is not None
            source = inspect.getsource(broker_class.delete)
            if "self.delete_plugin(" in source:
                source = inspect.getsource(getattr(broker_class, "delete_plugin"))
            with self.subTest(kind=kind):
                self.assertIn("cache_invalidations()", source)
