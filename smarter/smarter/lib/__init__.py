"""
The framework on which the Smarter apps are built.

It contains code that several apps need and that isn't specific to any of them. This package imports nothing from
``smarter.apps``, so that the dependencies point in one direction, from the apps to the framework. A unit test,
``smarter/tests/test_lib_layering.py``, enforces this rule. Code that needs an app belongs in that app.

- :mod:`smarter.lib.cache` accesses Redis, and tolerates its outages.
- :mod:`smarter.lib.celery_conf` configures Celery and its queues.
- :mod:`smarter.lib.django` extends Django: base classes for models, views and management commands, middleware,
  validators and waffle switches.
- :mod:`smarter.lib.json` and :mod:`smarter.lib.typing` are used instead of the standard library's ``json`` module and
  of ``dict[str, Any]``.
- :mod:`smarter.lib.logging` is used instead of the standard library's ``logging`` module.
- :mod:`smarter.lib.manifest` parses manifests, and defines their keys and exceptions.
- :mod:`smarter.lib.openai` describes the messages, tools and models of OpenAI's api.
- :mod:`smarter.lib.reports` defines the data of the usage reports.
- :mod:`smarter.lib.unittest` contains the base class and helpers of the unit tests.

Functions that don't require a framework, e.g. for strings and dictionaries, are in :mod:`smarter.common`.
"""
