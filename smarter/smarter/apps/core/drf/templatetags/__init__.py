"""
The template filters of the API Keys app, for Django's HTML templates.

Django looks for a template library in the ``templatetags`` package of each app. This one has a single library,
:mod:`~smarter.apps.core.drf.templatetags.custom_filters`, which a template loads with ``{% load custom_filters %}``.
Its filter restores text that was escaped on its way to the template.
"""
