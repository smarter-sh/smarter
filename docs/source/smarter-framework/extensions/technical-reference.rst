Technical Reference
===================

The Extension framework, :mod:`smarter.apps.backoffice.llmtool.extension`, installs Python packages that add tools for LLMs
to a running platform. An Extension's own code imports only the public classes of that module: the
:doc:`tool protocol <reference/protocol>` and the :doc:`testing helpers <reference/testing>`. The other pages describe how
the platform handles an Extension:

- **What an Extension is**: its :doc:`pyproject.toml <reference/pyproject>`, its :doc:`archive <reference/archive>`, a zip
  file, its :doc:`settings <reference/settings>`, and the :doc:`database models <reference/models>` that store them.
- **How it is installed**: the signed :doc:`registry <reference/registry>` of released Extensions, the
  :doc:`installer <reference/installer>`, which makes every change of an Extension's state, and the
  :doc:`resources <reference/resources>` that an Extension brings along.
- **How it runs**: a third party's code runs in a separate worker that holds none of the platform's credentials. The
  :doc:`loader <reference/loader>` imports it there, :doc:`inspection <reference/inspection>` finds out what its tools are,
  and the :doc:`toolkit <reference/toolkit>` offers them to an LLM.
- **How it is managed**: the :doc:`REST api <reference/api>`, the web console's pages and the
  :doc:`Django admin <reference/admin>`. Only superusers install, update or configure an Extension.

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
