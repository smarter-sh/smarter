Smarter Harness
===============

A large language model does one thing: it reads text and writes more. Everything else that people expect of an AI
application, that it remembers the conversation, looks up real data, stays within a budget and refuses what it should
refuse, is done by the code around the model. That code is called a harness, and in Smarter it is the harness app.

.. image:: /_static/harness.svg
   :alt: SmarterHarness.harness() takes one prompt, sent from Smarter Chat, the web console's workbench or the chat
         api, through five steps: begin, prepare, ask the LLM, the tool rounds, and finish. A cached answer, an
         Interview step, a blocked guardrail or a used-up budget answers the prompt without the LLM and goes straight
         to finish, as any other error does. A tool call may wait for the person in the chat, or for an approver,
         whose decision a worker finishes. The Provider's ProviderApi sends each request in the OpenAI Chat
         Completions or Anthropic Messages api. The toolkits of the LLMClient's resources and Smarter's built-in
         tools are offered in prepare and answered in the tool rounds. The class is built from one mixin per step,
         in lifecycle, on one mixin per rule, in base.
   :width: 100%

Every prompt runs through it, whichever LLMClient it is for and whichever company's model answers. That is why a
:doc:`Guardrail </smarter-resources/smarter-guardrail>`, a budget or a new kind of tool works in every application as soon
as it exists: it is applied in one place.

What Happens to a Prompt
------------------------

1. **Begin.** The harness records who is prompting, and who pays.
2. **Prepare.** It checks the budgets, adds the message to the saved conversation, runs the input Guardrails, and chooses
   the tools to offer the model.
3. **Ask the LLM.** It sends the conversation in the api that the :doc:`Provider </smarter-resources/smarter-provider>`
   speaks. A long conversation is compacted first.
4. **Run the tools.** When the model calls tools, the harness runs them, adds the results to the conversation, and asks
   again, until the model answers in words. A call that a person must allow pauses the prompt until they do.
5. **Finish.** It charges each resource that took part, saves the conversation, and returns the answer.

Some prompts never reach the model. A cached answer, an Interview's next step, a blocked message or a used-up budget is
answered by Smarter itself, at no cost.

Following a Prompt with Signals
-------------------------------

The harness sends a Django signal at each of these steps, so your own Django app can measure, record or react to every
prompt without a change to Smarter. For example, this receiver counts the prompts that a budget turned away:

.. code-block:: python

    from django.dispatch import receiver

    from smarter.apps.backoffice.harness.signals import ANSWERED_BY_BUDGET, prompt_answered_locally

    from .tasks import count_refused_prompt


    @receiver(prompt_answered_locally, dispatch_uid="acme_prompt_answered_locally")
    def handle_prompt_answered_locally(sender, prompt, answered_by, **kwargs):
        if answered_by == ANSWERED_BY_BUDGET and prompt is not None:
            count_refused_prompt.delay(prompt.pk)

A receiver runs before the prompt continues, so hand slow work to a Celery task, as this one does. Several signals carry
the conversation, which is private to the person who had it. See :doc:`harness/signals` for each signal and its
arguments, and :doc:`/smarter-framework/django-signals` for how to connect a receiver.

.. seealso::

    - :doc:`/adr/045-harness-base-class`
    - :doc:`/adr/050-toolkits`
    - :doc:`/adr/056-harness-app`

Technical Reference
-------------------

.. automodule:: smarter.apps.backoffice.harness
    :no-members:

.. automodule:: smarter.apps.backoffice.harness.harness
    :members: SmarterHarness
    :show-inheritance:

.. toctree::
   :maxdepth: 1

   harness/lifecycle
   harness/base
   harness/prompt_cache
   harness/protocols
   harness/providers
   harness/signals
   harness/utils
   harness/validators
