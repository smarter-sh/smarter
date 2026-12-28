"""
Settings of django-waffle, which provides the feature switches of the platform.

An administrator turns a switch on or off in the Django admin, or with ``manage.py waffle_switch``, without a restart.
:mod:`smarter.lib.django.waffle` defines Smarter's switches and their default states.
"""

WAFFLE_CREATE_MISSING_SWITCHES = True
"""
Create a switch that doesn't exist when it is checked, so that it appears in the admin.

django-waffle creates it as inactive. Smarter creates its own switches with their default states before django-waffle
can. See :func:`smarter.lib.django.waffle.is_active.create_missing_switch`.
"""
