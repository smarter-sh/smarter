List Actions: Clone, Rename and Delete
======================================

Every resource list in the web console offers Clone, Rename and Delete on its rows. The three apis behind them, siblings
of the list api under ``/api/web/<app label>/`` (see :doc:`/smarter-framework/developer-reference/web-console-api`), behave the same way for every kind of
resource, so their logic lives in one place: :class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiCloneView`,
:class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiRenameView` and
:class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiDeleteView`.

Each finds the resource with the user's permission (anyone who may read a resource may clone it; only its owner may
rename or delete it), acts on it, invalidates the user's cached resources, and answers with the resource, or with
``{"error": "..."}`` and a status: 400 for a missing parameter or a refusal, 404 for a resource that the user may not act
on, and 500 for an unexpected error, whose text is never sent.

An app declares its resource once, in a subclass of
:class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListApiActionView`, and subclasses each verb with it:

.. code-block:: python

    # apps/backoffice/guardrail/views/listview/api.py
    class GuardrailListApiActionMixin(SmarterListApiActionView):
        model = Guardrail
        serializer_class = GuardrailSerializer
        id_kwarg = "guardrail_id"

        def invalidate_caches(self, user_profile: UserProfile) -> None:
            invalidate_all_cached_guardrails_for_user_profile(user_profile=user_profile)


    class GuardrailListApiCloneView(GuardrailListApiActionMixin, SmarterListApiCloneView):
        """Clone a Guardrail that the user may read."""

A resource whose action differs overrides one hook. A custom domain refuses to be deleted while an LLMClient uses it,
in ``delete_row()``. A plugin clones its selector, prompt and data, in ``clone_row()``. A vectorstore refuses a name that
its owner already uses, with a 409. A hook refuses with
:class:`~smarter.apps.core.account.api.web.listview.actions.SmarterListActionRefusedError`, whose message is written for the user.

.. automodule:: smarter.apps.core.account.api.web.listview.actions
    :members:
    :undoc-members:
    :show-inheritance:
