.. index:: ! Smarter Extension Protocol, Extension; protocol

.. _extension-tool-protocol:

Smarter Extension Protocol
==========================

The Smarter Extension Protocol is the contract between a Smarter Extension and the platform that runs it. It says
what an Extension contains, what each of its tools declares, what a tool receives and returns, and what its code
may do. An Extension that follows it can be installed on any Smarter platform, and any platform can refuse one that
doesn't, before it runs.

This page is the whole protocol. To build an Extension step by step, see :doc:`developer-guide`.

In Brief
--------

1. An Extension is a zip archive that holds a ``pyproject.toml`` and one Python package.
2. The ``pyproject.toml`` names the Extension, its tools, its settings, and the platforms it works with.
3. Each tool is a class: a name, a Pydantic model of its arguments, a description, and a ``call()`` method.
4. The platform offers the tools to an LLM. When the LLM calls one, the platform validates the arguments, runs
   ``call()`` in a sandbox, and gives the LLM the result or an error.

The examples on this page are from the official weather Extension,
`smarter-sh/smarter-extension-weather <https://github.com/smarter-sh/smarter-extension-weather>`__. Its one tool,
``get_weather``, takes these arguments:

.. code-block:: python
    :caption: weather/models.py

    class WeatherArguments(BaseModel):
        """The arguments of get_weather."""

        location: str = Field(..., min_length=1, description="The city and state or country, e.g. San Francisco, CA")
        unit: Unit = Field("METRIC", description="Metric, or US customary, units.")

This is the tool. ``geocode()`` and ``weather()``, which call the third-party services, are in the Extension's own
``services.py``:

.. code-block:: python
    :caption: weather/tools.py

    """The weather extension's tools."""

    from pydantic import JsonValue
    from smarter.apps.backoffice.llmtool.extension import ExtensionContext, ExtensionToolError, SmarterExtensionTool

    from .models import WeatherArguments, WeatherResult
    from .services import UNITS, ForecastError, GeocodingError, geocode, weather


    class GetWeather(SmarterExtensionTool):
        """Get the current weather, and the forecast for the next 24 hours, for a location."""

        name = "get_weather"
        arguments_model = WeatherArguments
        cache_ttl = 3600
        """A forecast changes slowly, and depends only on the location, the unit and the settings, not on who asks."""

        def call(self, arguments: WeatherArguments, context: ExtensionContext) -> JsonValue:
            settings = context.settings
            try:
                place = geocode(arguments.location, settings.google_maps_api_key.get_secret_value())
                found = weather(place, arguments.unit, settings.weather_api_url)
            except GeocodingError as e:
                raise ExtensionToolError(f"Could not find {arguments.location}: {e}") from e
            except ForecastError as e:
                raise ExtensionToolError(f"The weather service is unavailable: {e}") from e
            context.logger.info("get_weather found %s", place.address)
            return WeatherResult(
                location=place.address,
                latitude=place.latitude,
                longitude=place.longitude,
                timezone=found.timezone,
                units=UNITS[arguments.unit],
                current=found.current,
                forecast=found.forecast,
            ).model_dump(mode="json")

and this is the ``pyproject.toml`` that declares it:

.. code-block:: toml
    :caption: pyproject.toml

    [project]
    name = "smarter-extension-weather"
    version = "1.0.0"
    description = "Current weather and a 24-hour forecast for any location."
    authors = [{ name = "The Smarter Project" }]
    license = "AGPL-3.0"
    requires-python = ">=3.12"
    dependencies = [
        "googlemaps>=4.10",
        "openmeteo-requests>=1.4.0",
    ]

    [project.urls]
    Homepage = "https://github.com/smarter-sh/smarter-extension-weather"

    [tool.smarter]
    slug = "weather"
    package = "weather"
    display-name = "Weather"
    requires-smarter = ">=0.27"
    tools = ["weather.tools:GetWeather"]
    timeout = 30

    [[tool.smarter.settings]]
    name = "google_maps_api_key"
    type = "secret"
    required = true
    description = "A Google Maps Geocoding API key, which finds the latitude and longitude of a location."

    [[tool.smarter.settings]]
    name = "weather_api_url"
    type = "url"
    default = "https://api.open-meteo.com/v1/forecast"
    description = "The Open-Meteo forecast api."

The Archive
-----------

The archive's root holds the ``pyproject.toml`` and the package. Both may be in one top-level directory instead, as
in GitHub's source archives.

- The package must have an ``__init__.py``. Its module docstring, in reStructuredText, is the Extension's
  documentation.
- An archive may be at most 10 MB, expand to at most 50 MB, and hold at most 2000 files.
- It may not contain links, or paths that leave its directory.
- The package's modules import each other with relative imports, because the platform imports each version under a
  name of its own.

The Declaration
---------------

``pyproject.toml`` must have a ``[project]`` table, with a ``name`` and a ``version``, and a ``[tool.smarter]``
table, with these three fields:

``slug``
    The Extension's permanent identifier, e.g. ``weather``.

``package``
    The Python package that holds its code.

``tools``
    Its tools' classes, at least one, as ``<module>:<class>``.

The table can also declare settings, waffle switches, a timeout, an icon and the Smarter versions that the Extension
works with. An unknown field in it is an error. Every field is described in :doc:`pyproject-reference`.

A Tool's Declaration
--------------------

A tool is a subclass of :class:`~smarter.apps.backoffice.llmtool.extension.protocol.SmarterExtensionTool`.

.. list-table::
   :header-rows: 1
   :widths: 22 12 66

   * - Member
     - Required
     - Meaning
   * - ``name``
     - Yes
     - The tool's name, unique within its Extension: letters, digits and underscores, starting with a letter, at
       most 48 characters.
   * - ``arguments_model``
     - Yes
     - A Pydantic model of the tool's arguments. Its JSON Schema is what the LLM is told the tool accepts.
   * - The class docstring, or ``description``
     - Yes
     - The tool's description for the LLM. Only its first 1024 characters are used.
   * - ``call()``
     - Yes
     - The method that does the work.
   * - ``cache_ttl``
     - No
     - Seconds to cache the tool's results, by its arguments and the Extension's settings. The default, 0, caches
       nothing. Set it only for a tool that changes nothing, and whose result doesn't depend on ``context.caller``,
       such as a weather forecast. The one exception is ``end_user_id``: each signed-in user's results are cached
       separately. Errors are never cached. See :doc:`/smarter-framework/developer-reference/lib/caching`.
   * - ``requires_end_user``
     - No
     - Whether the tool needs to know the chat's signed-in user, ``context.caller.end_user_id``. ``True`` offers it
       to the LLM only in authenticated sessions. The default is ``False``.

The LLM sees the tool as ``ext_<slug>_<name>``, with the slug's hyphens as underscores, e.g.
``ext_weather_get_weather``. A name longer than 64 characters is shortened, and ends with a hash.

The protocol is a base class, not a :class:`typing.Protocol`, because the base class does part of the work. The
tool's definition and the validation of its arguments both come from ``arguments_model``, so what the LLM is told
can never disagree with what the tool accepts.

What a Tool Receives
--------------------

The platform creates a new instance of the class for each call, and calls ``call(self, arguments, context)``.

``arguments`` is an instance of ``arguments_model``, already validated.

``context`` is an :class:`~smarter.apps.backoffice.llmtool.extension.protocol.ExtensionContext`:

.. list-table::
   :header-rows: 1
   :widths: 34 66

   * - Member
     - Meaning
   * - ``settings``
     - One attribute for each setting that the Extension declares. A secret is a :class:`pydantic.SecretStr`, and a
       setting with neither a value nor a default is ``None``.
   * - ``caller``
     - Who called the tool: ``account_number``, ``user_id``, ``llmclient_name`` and ``end_user_id``. Each may be
       ``None``. ``user_id`` is a Smarter user. ``end_user_id`` is the id of the chat's signed-in user, in the
       application that embeds the chat (see :doc:`/smarter-resources/smarter-llmclient`). It is personal data, so
       never log it.
   * - ``switch_is_active(name)``
     - Whether one of the Extension's own waffle switches was on when the tool was called.
   * - ``slug`` and ``version``
     - The Extension's slug, and the version that is running.
   * - ``logger``
     - A logger named ``smarter_extensions.<slug>``. Never log a secret or a person's data.

What a Tool Returns
-------------------

``call()`` returns any JSON value, and the LLM reads it as it is. When something goes wrong, the LLM gets
``{"error": "<message>"}`` instead, and the chat goes on, so the LLM can correct itself or explain:

.. list-table::
   :header-rows: 1
   :widths: 38 62

   * - What happened
     - What the LLM is told
   * - The LLM's arguments aren't valid
     - What is wrong with them. ``call()`` doesn't run.
   * - The tool raised :class:`~smarter.apps.backoffice.llmtool.extension.protocol.ExtensionToolError`
     - The exception's message. Write it for the LLM.
   * - The tool raised any other exception
     - ``The tool failed:``, with the exception's type and message. Catch exceptions whose message might hold
       something private.
   * - The tool ran longer than ``timeout``
     - That it did not finish. The default is 30 seconds, and the most is 300.
   * - The result isn't JSON
     - That the result is not JSON.

What an Extension's Code May Do
-------------------------------

On a platform that runs the tool worker, an Extension's code runs in a sandbox, the Extension worker. Write it for
that environment:

- **It has no database**, and none of the platform's credentials. Use only what ``arguments`` and ``context`` hold.
- **It can connect to public internet addresses.** A platform's network policies may block private ones.
- **It keeps nothing between calls.** Each call runs in a new process. Use ``cache_ttl`` to reuse results.
- **It imports only what the platform has installed.** Declare libraries in ``dependencies``, which the platform
  checks and never installs.
- **It does no work when it is imported.** The code is imported when it is installed, where it has 15 seconds, and
  again for each call.

An Extension has no lifecycle hooks, Django models, migrations, URL routes or Celery tasks. It can ship SAM
manifests of plugins, connections and Secrets, within the limits that :doc:`lifecycle` describes.

A platform without the tool worker runs only Official Extensions, and runs them in the app. See
:doc:`/smarter-platform/system-administration/llm-providers-and-extensions/extensions`.

When the Platform Refuses an Extension
--------------------------------------

The platform checks all of this before it saves anything, and the message says what is wrong. It refuses an
Extension when:

- its archive or its ``pyproject.toml`` breaks a rule above;
- it needs a Python version, a Smarter version or a library that the platform doesn't have;
- its version is already installed from a different archive, because a released version never changes;
- it ships a manifest that an Extension may not apply;
- it isn't Official, and the platform has no sandbox;
- its code can't be imported, or a class in ``tools`` isn't a valid tool;
- two of its tools have the same name.

To make most of these checks yourself, run ``manage.py validate_extension`` on the Extension's source. A unit test
can also assert that a tool's
:meth:`~smarter.apps.backoffice.llmtool.extension.protocol.SmarterExtensionTool.problems` is empty: see :doc:`testing`.

The classes are documented in :doc:`reference/protocol`.
