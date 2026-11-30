"""Django-waffle settings: the feature switches."""

WAFFLE_CREATE_MISSING_SWITCHES = True
"""
If True, enables automatic creation of missing waffle switches in the database during deployment.

jobs. This is intended to simplify management of waffle switches in Smarter deployments.
"""
