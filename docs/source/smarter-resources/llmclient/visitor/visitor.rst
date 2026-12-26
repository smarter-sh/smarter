Visitor Profiles
================

A good assistant knows the person that it is talking with. This Django app, ``smarter.apps.backoffice.visitor``, keeps what
people tell an LLMClient about themselves, and what their likes and dislikes show, for their next visit. It does so only
when they have agreed. :doc:`Smarter LLM Client </smarter-resources/smarter-llmclient>` explains how to turn on profiles
and memory.

.. image:: /_static/resources/visitor.svg
   :alt: On the first visit. The person: I'm studying for the May exam. The assistant: Good. Shall we begin with
         chapter one? Smarter remembers: Exam in May, they said so; Short answers, their likes show it. A month
         later. The person: Hello again. The assistant: Welcome back. How is your exam revision going? Only with
         consent: Your page asks them first. Forget me: Deletes it at once. 90 days by default: After the last visit,
         it goes.
   :width: 100%
   :class: img-bottom-margin

.. toctree::
   :maxdepth: 1

   models
   visitors
   dossiers
   profiles
   personalization
   memories
   tasks

.. automodule:: smarter.apps.backoffice.visitor
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.visitor.admin
    :members:
    :undoc-members:
    :show-inheritance:
