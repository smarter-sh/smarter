Account, User and Budget Manifests
==================================

The Account, User and Budget manifests read and change the account app's models, and their models and brokers
live in an app of their own, :mod:`smarter.apps.core.identity`. They are built on the SAM engine,
:mod:`smarter.apps.core.manifest`, which is built on the account app, so the account app itself holds only
identity and tenancy.

.. toctree::
   :maxdepth: 2

   sam/brokers
   sam/enum
   sam/models
   sam/signals
   sam/example-manifests
