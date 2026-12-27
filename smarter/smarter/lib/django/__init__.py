"""
Extensions of Django that several of Smarter's apps use.

The package contains middleware, base classes for models, views, serializers and management commands, validators, static
file storage, and caching of list pages. It is independent of the apps in ``smarter.apps`` and never imports them. Code
that needs a model of an app belongs in that app.
"""
