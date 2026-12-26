Front Office
============

An organization adopts AI to get something done: to answer its customers, to help a student through a course, to take an
order at midnight. Models, databases and guardrails become useful at the moment when somebody can sit down and talk to
them. The front office holds the apps where that happens.

.. image:: /_static/landing/front-office.svg
   :alt: A chat window at four minutes past midnight, in which an assistant takes a pizza order and gives its price.
         Beside it, what people do in the front office: ask a question (LLMClient), complete a task (Interview), place
         an order (Catalog) and build an application (App Builder). The front office uses the back office, and both
         stand on the core.
   :width: 100%
   :class: img-bottom-margin

At its center is the :doc:`LLMClient </smarter-resources/smarter-llmclient>`, the application that a person actually meets. Its
manifest names a model, writes its instructions, and lists the tools and guardrails that it uses. Those parts come from the
:doc:`back office </smarter-backoffice>`, and the :doc:`core </smarter-core>` decides who may use them. The LLMClient gives
them a purpose, a voice and an address on the web.

The other apps extend what a person can do there. Together they make the front office the place to start if you are new to
Smarter: begin with the application that you want people to have, and follow its links to the parts that it needs.

In the source, the group is `smarter/apps/frontoffice <https://github.com/smarter-sh/smarter/tree/main/smarter/smarter/apps/frontoffice>`__.

What People Do Here
-------------------

**Talk to an application.** An :doc:`LLMClient </smarter-resources/smarter-llmclient>` answers in the web console's workbench
while you build it, and on its own web address, or inside your website, once you deploy it.

**Complete a task.** An :doc:`Interview </smarter-resources/smarter-interview>` leads a conversation through a fixed set of
questions, such as an intake form. A :doc:`Catalog </smarter-resources/smarter-catalog>` lists what a business sells, so that an
Interview can take an order and get its prices right.

**Build an application.** :doc:`App Builder </smarter-framework/smarter-app-builder>` designs one with you. Describe what you
need in your own words, and it writes the manifests.

**Arrive.** The :doc:`Doodle </smarter-framework/developer-reference/react-integration/doodle>` is the illustration that greets
people on the sign-in page, decorated for the day.

**Open the doors.** :doc:`Platform administration </smarter-frontoffice/platform-admin>` sets up a new platform, with its
first accounts and example applications. Its work reaches every other app, so it sits above them all.

The Front-Office Apps
---------------------

.. toctree::
   :maxdepth: 1

   App Builder <smarter-framework/smarter-app-builder>
   Catalog <smarter-resources/smarter-catalog>
   Doodle <smarter-framework/developer-reference/react-integration/doodle>
   Interview <smarter-resources/smarter-interview>
   LLMClient <smarter-resources/smarter-llmclient>
   Platform Admin <smarter-frontoffice/platform-admin>
