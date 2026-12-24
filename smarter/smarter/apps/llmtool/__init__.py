"""
The import path of the Extension api that extensions published before the apps were grouped.

Until the apps were split into ``core``, ``backoffice`` and ``frontoffice``, the llmtool app was
``smarter.apps.llmtool``, and every extension's code imported its base classes from
``smarter.apps.llmtool.extension``. Their published releases still do, and a platform that upgrades
keeps the versions it has installed, so this package keeps that path working. It is not a Django
app: it holds no models, and only re-exports the Extension api of
:mod:`smarter.apps.backoffice.llmtool.extension`.

New extension code imports from :mod:`smarter.apps.backoffice.llmtool.extension`.
"""
