Developer Technical Reference
===============================

This reference covers what spans Smarter's whole codebase, for programmers who change the platform itself:

- **The web console's backend**: how Django serves the React console, the JSON endpoints that the console calls, and how
  its text is translated.
- **Shared Python code**: the enumerations, the mixins, the settings object, the utilities, and ``smarter.lib``, the
  library that every app builds on.
- **The development process**: how coding agents work in the repository, and how the project builds, tests and releases
  Smarter.

Each Django app is documented with its group: the :doc:`front office </smarter-frontoffice>`, the
:doc:`back office </smarter-backoffice>` or the :doc:`core </smarter-core>`. To build with Smarter instead of changing it,
start at the :doc:`Smarter API </smarter-framework/smarter-api>` or the
:doc:`SDKs </smarter-framework/smarter-sdks>`.

.. toctree::
   :maxdepth: 1
   :caption: Technical Reference

   developer-reference/agentic-development
   developer-reference/react-integration
   developer-reference/web-console-api
   developer-reference/translations
   developer-reference/smarter-enum
   developer-reference/smarter-types
   developer-reference/smarter-mixins
   developer-reference/smarter-settings
   developer-reference/smarter-utils
   developer-reference/smarter-devops
   developer-reference/lib
