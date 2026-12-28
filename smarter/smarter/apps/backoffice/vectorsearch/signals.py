"""
Signals of the vectorsearch app.

:data:`vectorsearch_called` announces each run of a Vectorsearch, from the REST api or an LLM's tool call. The receiver
in :mod:`smarter.apps.backoffice.vectorsearch.receivers` logs it.
"""

from django.dispatch import Signal

vectorsearch_called = Signal()
"""
Sent when a Vectorsearch is about to search, after its budgets allowed the run.

:param vectorsearch: The :class:`~smarter.apps.backoffice.vectorsearch.models.Vectorsearch`.

.. code-block:: python

    vectorsearch_called.send(sender=run_vectorsearch, vectorsearch=vectorsearch)
"""
