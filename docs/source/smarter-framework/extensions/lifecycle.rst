The Extension Lifecycle
=======================

An Extension is installed, configured, enabled, updated, rolled back, disabled and uninstalled by
a platform administrator. An Extension declares what it needs, and the platform does the work at each
step: settings, waffle switches, and SAM resources. None of an Extension's own code runs at these steps,
except to list its tools.

Waffle Switches
---------------

An Extension can own `waffle <https://waffle.readthedocs.io/>`__ switches, which an administrator
turns on and off in the admin console, for example to log more, or to try a new behavior:

.. code-block:: toml

    [[tool.smarter.switches]]
    name = "verbose"
    description = "Adds the forecast's raw response to the logs."
    default = false

The switch is created as ``ext_<slug>_<name>``, with the slug's hyphens as underscores, e.g.
``ext_weather_verbose``, when the Extension is installed, and deleted when it is uninstalled. A tool
reads it with ``context.switch_is_active("verbose")``.

SAM Resources
-------------

An Extension can create Smarter resources, such as a Secret or a Plugin, by shipping their
manifests in its package's ``manifests/`` directory. They are applied, in filename order, through
the same brokers as ``smarter apply``, and owned by the platform's administrator. Because they are
applied with the administrator's permissions, the platform limits what they may do, and refuses to
install an Extension that breaks one of these rules:

- **Their kinds** are Secrets, ApiConnections, SqlConnections, and any kind of plugin. An Extension can't create
  a User, an Account, an api key or an LLMClient, for example.
- **Their names** are in snake case. Prefix them with the Extension's slug, because an Extension can't change
  a resource that it didn't create: if another one already has the name, the install is refused.
- **What they refer to** ships in the same archive. A connection names a Secret, and a plugin names a
  connection, that is also in the Extension's ``manifests/`` directory. For an api key that the administrator
  supplies, declare a secret setting instead.

Smarter records each resource it creates. Uninstalling the Extension deletes them; an update
applies the new version's SAM manifests, and deletes the resources that the new version no longer
ships.

How Code Is Loaded
------------------

The Extension worker imports an Extension's code, so that the app doesn't. An installed version's archive is stored in the database,
and the app publishes it in the cache, where the Extension worker reads it:

- **When it is installed**, the worker imports the code, and returns each tool's name, description,
  parameters and cache time. The app checks them, and saves them with the version. Every prompt is then
  built from what was saved, so a tool's description can't change from one prompt to the next.
- **When an LLM calls a tool**, the worker imports the code again, in a new process, checks the
  arguments with the tool's model, and runs the call.

A platform that doesn't run the worker runs only Official Extensions, and runs them in the app. See
:doc:`../../smarter-platform/system-administration/llm-providers-and-extensions/extensions`.

Each version is imported under a name of its own, so tool calls that are running during an update finish on
the old code. This is why an Extension's modules must import each other with relative imports. They
should do no work when they are imported, because the worker imports them for every call.
