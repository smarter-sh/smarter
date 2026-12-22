Welcome Dialog React Component
===================================

The Welcome dialog greets a new user on the first web console page that they
visit, and gives them a short tour of the platform in eight steps: what Smarter
is, what their new account is preloaded with, the generative AI technologies
that they can try with it, connecting MCP servers (MCPClient resources, which
the dialog calls MCP Servers, the name new users know), retrieval-augmented
generation with Vectorstores (whose cloud infrastructure costs real money for as
long as it exists), self-hosting open models from Hugging Face with an
LLMHost (whose cloud infrastructure costs real money for as long as it runs),
how Smarter runs in production on Kubernetes, the cloud orchestration
technology behind platforms such as Netflix, YouTube and TikTok, and where to
start. Its last step links to the Get
Weather example LLMClient, the Prompt Workbench's list of LLMClients, this
documentation, and the project's website. Its text and its orange accent follow
the welcome email that the platform sent the user, so that the dialog reads as
the next page of that email.

Each time the dialog opens, it picks one of its steps at random, and that step
shows a **Did you know?** note below its illustration: a piece of trivia about
the Smarter project, also picked at random, such as how it is coded in part with
agentic AI, its Architecture Decision Records, its SDKs, or the languages that
the web console speaks. The facts, and the unstyled note, come from
:doc:`@smarter/didyouknow <didyouknow>`, and the dialog styles the note as a card
of its own. On a phone, where the illustration shrinks into a band above the
text, the note is hidden.

The dialog's first step has a **Show at startup** box, which is ticked for a new
user. While it is ticked, the dialog opens by itself on the first web console page
that the user visits each time they sign in. When the user closes the dialog, in
any way, or reaches its last step, the dialog records the box's choice. Unticked,
the date is stored in ``UserProfile.welcomed_at``, so the dialog doesn't open by
itself again, on any device or browser. Ticked, the date is cleared. Either way,
a flag in the user's session keeps it from opening by itself again until they
next sign in. The user can take the tour again at any time from **Welcome Tour**
in the user menu, and tick or untick the box there: any element with the
``data-smarter-welcome-open`` attribute opens it.

While the dialog is closed, the app shows the first of the
:doc:`onboarding hints <onboarding>`: a sparkling spotlight on the sidebar's
**LLM Clients** link, with the note "Start building your AI masterpiece here."

Unlike the other React components, which each have their own page,
``@smarter/welcome`` is part of the web console's frame. The single-page console
(:doc:`ADR-035 </adr/035-single-page-app>`) renders ``Welcome``, from the
package's ``src/index.ts``, in its layout, ``src/routes/Layout.tsx``, on every
page for a signed-in user. ``welcomeContext()``, in the console's
``src/lib/welcome.ts``, builds its props from the console's session,
``GET /api/web/session/``: the dialog's state under ``welcome``, ``show``
(whether it opens by itself when the console loads) and ``showAtStartup`` (the box), the
user's first name, the logo, the onboarding state, and the urls of the welcome
api, ``/api/web/dashboard/welcome/``, and of ``welcome/dismiss/``, which records
the box's choice. Its illustrations are the Keen theme's ``dozzy-1`` set, which
has a version of each for the dark theme. The dialog is a modal: Escape, its
close button, Skip tour and a click outside of it close it, the arrow keys move
between its steps, and Tab keeps the focus inside it.

API
---

.. automodule:: smarter.apps.backoffice.dashboard.views.views.api.welcome
   :members:
   :show-inheritance:
   :no-index:
