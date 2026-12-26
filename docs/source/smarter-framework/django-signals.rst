Django Signals and Annotations
==============================

Annotations, together with Django signals and receivers, are the principal means for other software engineering
teams to build robust integrations with the Smarter platform. They let your team attach its own data to Smarter
resources and act on it, without forking Smarter, changing its database schema, or waiting for a Smarter release:

- **Annotations carry your data.** The people who write a manifest declare, in the same document that defines the
  resource, how your systems should treat it, for example its cost center, its owning team, its data classification,
  or the identifier of the record that mirrors it in your CMDB. The data travels with the resource through
  ``apply``, ``describe``, version control and code review, like the rest of the manifest.
- **Annotation handlers tell you when your data changes.** A handler is a function that your Django app registers
  for a key prefix that it owns, such as ``acme.com``. Smarter calls it whenever an annotation with that prefix,
  or one of its subdomains, is added, changed or removed on any resource, including when the resource is deleted.
  This is what a controller that watches an annotation does in Kubernetes.
- **Signals tell you when to act.** Smarter sends a `Django signal <https://docs.djangoproject.com/en/stable/topics/signals/>`__
  at each significant event in a resource's life. A receiver, a function that your Django app connects to a signal,
  runs whenever the signal is sent, and receives the resource, from which it reads the annotations.
- **Queries find the resources.** Your code can ask which Smarter resources, of any kind, are associated with a
  record of yours, and your users can ask the same with an annotation selector.

Because Smarter never interprets annotations, and because handlers and receivers connect to Smarter rather than
change its code, your integration and the Smarter platform can each evolve independently.

Reading and Querying Annotations
--------------------------------

Every resource's model has an ``annotations`` property, a ``dict`` of strings, and the methods below. See
:doc:`/smarter-framework/developer-reference/smarter-annotation` for the complete API.

.. code-block:: python

    from smarter.apps.frontoffice.llmclient.models import LLMClient
    from smarter.apps.core.annotation.models import Annotation
    from smarter.apps.core.annotation.selectors import filter_by_annotations

    llmclient.annotations.get("acme.com/crm/account-id")      # "A-10042", or None

    # assign the whole map, as apply does; save() adds, changes and removes rows to match.
    llmclient.annotations = {**llmclient.annotations, "acme.com/crm/account-id": "A-20000"}
    llmclient.save()

    # or change one key, immediately, without saving the resource's other fields.
    llmclient.set_annotation("acme.com/crm/synced", "true")
    llmclient.remove_annotation("acme.com/crm/synced")

    # the LLMClients that map to CRM account A-10042.
    LLMClient.with_annotation("acme.com/crm/account-id", "A-10042")

    # the same, with a selector, applied to the LLMClients that a user may read.
    filter_by_annotations(LLMClient.objects.with_read_permission_for(user), ["acme.com/crm/account-id=A-10042"])

    # every Smarter resource, of any kind, that maps to CRM account A-10042.
    Annotation.objects.with_key("acme.com/crm/account-id", "A-10042").resources()

    # every annotation that your integration owns.
    Annotation.objects.with_prefix("acme.com")

``with_annotation()``, ``Annotation.objects`` and ``resources()`` don't check anyone's permissions. When you
answer a user, filter a queryset that does, as ``filter_by_annotations()`` above does.

Annotation Handlers
-------------------

Register a handler for your prefix in your app's ``AppConfig.ready()`` method:

.. code-block:: python

    # acme_integration/handlers.py
    from smarter.apps.core.annotation.handlers import AnnotationEvent, annotation_handler

    from .tasks import link_crm_account, unlink_crm_account


    @annotation_handler("acme.com")
    def crm_account(event: AnnotationEvent) -> None:
        if event.change.key != "acme.com/crm/account-id":
            return
        if event.change.action == "removed":
            unlink_crm_account.delay(event.model_label, event.object_id, event.change.old_value)
        else:
            link_crm_account.delay(event.model_label, event.object_id, event.change.new_value)

A handler is called once for each changed annotation, with an
:class:`~smarter.apps.core.annotation.handlers.AnnotationEvent`: the resource (``instance``), its model
(``model_label``, e.g. ``llmclient.LLMClient``) and primary key (``object_id``), and the change
(``change.key``, ``change.action``, which is ``added``, ``changed`` or ``removed``, ``change.old_value`` and
``change.new_value``). ``resource_deleted`` is true when the resource itself was deleted. Handlers run after the
database transaction commits, so they never see a change that was rolled back. An exception in a handler is
logged, and affects neither the resource nor the other handlers.

Only Smarter's own code may register a handler for ``smarter.sh`` or its subdomains.

To see every change to every resource's annotations, whatever its prefix, connect a receiver to the
:data:`~smarter.apps.core.annotation.signals.annotations_changed` signal instead. It is sent once per resource, with
the list of its changes.

Which Signals to Use
--------------------

- **Annotation handlers and** ``annotations_changed`` are sent when annotations change, and only then. See
  `Annotation Handlers`_.
- **Django's model signals**, ``post_save`` and ``post_delete``, are sent for every resource kind, because every
  resource is a Django model. ``post_save`` is sent when ``smarter apply`` creates or updates a resource, and
  ``post_delete`` when ``smarter delete`` deletes it. The receiver gets the model instance as ``instance``.
- **Smarter's own signals** are sent at events that are specific to a kind, for example ``llmclient_called``,
  ``llmclient_deployed``, ``plugin_called``, ``guardrail_blocked``, ``budget_exceeded``, ``secret_accessed`` and
  ``provider_suspended``. Each app declares its signals in its ``signals.py`` module, for example
  :mod:`smarter.apps.frontoffice.llmclient.signals`, and documents their arguments there. Most pass the resource itself, for
  example ``llmclient=`` or ``guardrail=``.
- **The harness's signals** follow one prompt from start to finish, for example ``prompt_prepared``,
  ``llm_tool_round_started``, ``prompt_paused``, ``prompt_answered_locally`` and ``prompt_finished``. See
  :doc:`/smarter-resources/smarter-harness`.

The signals of each app, with their arguments:

.. list-table::
   :widths: 20 80

   * - :doc:`Front office </smarter-frontoffice>`
     - :doc:`App Builder </smarter-framework/smarter-app-builder/signals>` |
       :doc:`LLMClient </smarter-resources/llmclient/signals>`
   * - :doc:`Back office </smarter-backoffice>`
     - :doc:`API </smarter-framework/smarter-api/code/signals>` |
       :doc:`Connection </smarter-resources/connection/signals>` |
       :doc:`Console </smarter-framework/developer-reference/smarter-console/signals>` |
       :doc:`Guardrail </smarter-resources/guardrail/signals>` |
       :doc:`Harness </smarter-resources/harness/signals>` |
       :doc:`LLMHost </smarter-resources/llmhost/signals>` |
       :doc:`LLMTool </smarter-resources/llmtool/signals>` |
       :doc:`MCPClient </smarter-resources/mcpclient/signals>` |
       :doc:`MCPServer </smarter-platform/system-administration/tools/mcpserver/signals>` |
       :doc:`Orchestrator </smarter-resources/orchestrator/signals>` |
       :doc:`Prompt </smarter-resources/prompt/signals>` |
       :doc:`Provider </smarter-resources/provider/signals>` |
       :doc:`Proxy </smarter-resources/proxy/signals>` |
       :doc:`Vectorsearch </smarter-resources/smarter-vectorsearch/signals>` |
       :doc:`Vectorstore </smarter-resources/smarter-vectorstore/signals>`
   * - :doc:`Core </smarter-core>`
     - :doc:`Account </smarter-resources/account/signals>` |
       :doc:`Annotation </smarter-framework/developer-reference/smarter-annotation>` |
       :doc:`Custom Domain </smarter-resources/customdomain/signals>` |
       :doc:`DRF </smarter-framework/developer-reference/smarter-drf/signals>` |
       :doc:`Identity </smarter-resources/account/sam/signals>` |
       :doc:`Infrastructure </smarter-framework/technologies/infrastructure/signals>` |
       :doc:`Journal </smarter-framework/developer-reference/smarter-journal/signals>` |
       :doc:`Secret </smarter-resources/secret/signals>`

Example
-------

These receivers open a ticket in the owning team's queue each time an LLMClient is deployed, and post its cost
center to a finance system each time one is applied. An annotation handler for ``acme.com`` would post the cost
center only when it changes:

.. code-block:: python

    from django.db import transaction
    from django.db.models.signals import post_save
    from django.dispatch import receiver

    from smarter.apps.frontoffice.llmclient.models import LLMClient
    from smarter.apps.frontoffice.llmclient.signals import llmclient_deployed

    from .tasks import open_ticket, sync_cost_center


    @receiver(post_save, sender=LLMClient, dispatch_uid="acme_llmclient_saved")
    def handle_llmclient_saved(sender, instance, created, **kwargs):
        cost_center = instance.annotations.get("acme.com/finance/cost-center")
        if cost_center is None:
            return
        # apply saves inside a database transaction. Act after it commits.
        transaction.on_commit(lambda: sync_cost_center.delay(instance.pk, cost_center))


    @receiver(llmclient_deployed, dispatch_uid="acme_llmclient_deployed")
    def handle_llmclient_deployed(sender, llmclient, **kwargs):
        owner = llmclient.annotations.get("acme.com/support/owner")
        if owner:
            open_ticket.delay(queue=owner, subject=f"LLMClient {llmclient.name} was deployed")

Writing Robust Django Receivers
--------------------------------

- **Register your app.** Put your receivers in a ``receivers.py`` module of your own Django app, import it from
  your ``AppConfig.ready()`` method, and add the app to ``INSTALLED_APPS``. See the
  :doc:`Developer Feature Checklist </smarter-framework/guides/developer-feature-checklist>`.
- **Keep receivers short, and fail safe.** Smarter sends its signals with ``send()``, so receivers run
  synchronously, in the web server or Celery worker process that sent the signal, and an exception that a receiver
  raises propagates to the operation that sent it. Catch your own errors, and hand slow work, such as calls to other
  systems, to a Celery task.
- **Act after the transaction commits.** ``apply`` saves a resource inside a database transaction. Use
  ``transaction.on_commit()``, as above, so that your integration never acts on a change that is rolled back.
- **Read tags after the save.** ``apply`` sets a resource's tags after it saves the resource, so a ``post_save``
  receiver can see the previous tags. To react to tag changes, connect to Django's ``m2m_changed`` signal.
  ``instance.annotations`` already holds the new annotations in a ``post_save`` receiver, but their rows are
  written just after it, so query ``Annotation.objects`` from an annotation handler, not from ``post_save``.
- **Be idempotent.** ``apply`` works like an upsert, so the same manifest can be applied many times, and
  ``post_save`` is sent each time. Use ``dispatch_uid`` so that each receiver is connected only once.
- **Treat missing annotations as normal.** Not every resource will carry your keys. Ignore resources that don't,
  and validate the values of those that do.
