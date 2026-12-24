Technical Reference
===================

The Extension framework is the ``smarter.apps.backoffice.llmtool.extension`` package, and its models are in
``smarter.apps.backoffice.llmtool.models.extension``. An Extension's code imports only the public classes of
:mod:`smarter.apps.backoffice.llmtool.extension`: the tool protocol and the testing helpers. The rest is how the platform installs, loads and runs Extensions.

.. toctree::
   :maxdepth: 1

   reference/protocol
   reference/models
   reference/pyproject
   reference/archive
   reference/settings
   reference/loader
   reference/inspection
   reference/installer
   reference/toolkit
   reference/registry
   reference/resources
   reference/testing
   reference/docs
   reference/api
   reference/admin
   reference/exceptions
