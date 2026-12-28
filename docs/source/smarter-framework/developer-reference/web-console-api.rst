Web Console Api
===============

The web console's React apps read and change data through the **web console api**, a set of JSON
endpoints under ``/api/web/``. It is the backend half of the
:doc:`Django-React Integration <react-integration>`, and the console's own backend: the list, clone, rename and delete
actions of every resource list page, the dashboard's widgets, the Prompt Passthrough's providers,
the server log stream, and the like. Every path that the console's pages fetch is under ``/api/``,
and every other path is a page. The reasons are in
:doc:`ADR-034: The Web Console Api </adr/034-web-console-api>`.

How it differs from the public api
----------------------------------

.. list-table::
   :header-rows: 1
   :widths: 20 40 40

   * -
     - ``/api/v1/``
     - ``/api/web/``
   * - Clients
     - The cli, the SDKs, any program
     - The web console's React apps only
   * - Authentication
     - An api key, in the ``Authorization`` header
     - The browser's Django session, with its CSRF token in the ``X-CSRFToken`` header
   * - Compatibility
     - Semantic versioning: a breaking change needs a new major version
     - None: an endpoint changes with the page that calls it
   * - Documented in
     - The OpenAPI document, at ``/docs/openapi/``
     - This page, and each endpoint's docstring
   * - Shape
     - Resources and commands
     - Whatever the page needs, e.g. one dashboard widget's rows

Both call the same models, brokers and helpers. A generic operation that other clients would want
belongs in ``/api/v1/`` too.

Layout
------

Each Django app mounts its endpoints at ``/api/web/<app label>/``, from its own
``api/web/urls.py``, beside its ``api/v1/urls.py``. :mod:`smarter.apps.backoffice.api.web.urls` includes them
all, and :mod:`smarter.apps.backoffice.api.urls` mounts it at ``web/``. Each module has a reverse names class,
``<App>ApiWebReverseNames``, whose ``namespace`` is ``api:web:<app>`` and whose names are derived
from the view classes, as :doc:`ADR-032 </adr/032-url-names>` describes.

A React app never builds these urls itself. The Django view that renders its page reverses the url
and passes it to the app in an attribute of its root element, as
:doc:`Django-React Integration <react-integration>` describes:

.. code-block:: python

    from smarter.apps.backoffice.guardrail.api.web.urls import GuardrailApiWebReverseNames
    from smarter.lib.django.shortcuts import reverse

    url = reverse(GuardrailApiWebReverseNames.namespace, GuardrailApiWebReverseNames.listview_all)
    # "/api/web/guardrail/listview/"

The resource lists
------------------

Every resource list page has the same five endpoints, all POSTs, served by a
:class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView` and the shared clone, rename and delete views
(see :doc:`List Actions </smarter-resources/account/listview-actions>`).
The actions are siblings of ``listview/``, so a React app derives them from its list url with
``actionUrl()`` in ``@smarter/common``.

.. list-table::
   :header-rows: 1
   :widths: 50 50

   * - Path
     - Does
   * - ``listview/``, ``listview/<owned|shared|all>/``
     - One page of the list. See :doc:`List Pagination, Search and Sorting <smarter-platform>`.
   * - ``clone/<id>/<new_name>/``
     - Copies the resource for the user.
   * - ``rename/<id>/<new_name>/``
     - Renames it.
   * - ``delete/<id>/``
     - Deletes it, unless something uses it.

.. list-table::
   :header-rows: 1
   :widths: 30 40 30

   * - List
     - Prefix
     - Reverse names
   * - API Keys
     - ``/api/web/authtoken/``
     - ``AuthTokenApiWebReverseNames``
   * - Budgets
     - ``/api/web/account/budget/`` (``listview/`` and ``delete/`` only)
     - ``AccountApiWebReverseNames``
   * - Connections
     - ``/api/web/connection/``
     - ``ConnectionApiWebReverseNames``
   * - Custom Domains
     - ``/api/web/customdomain/``
     - ``CustomDomainApiWebReverseNames``
   * - Guardrails
     - ``/api/web/guardrail/``
     - ``GuardrailApiWebReverseNames``
   * - Infrastructure resources
     - ``/api/web/infrastructure/`` (``listview/`` only)
     - ``InfrastructureApiWebReverseNames``
   * - LLMClients (the workbench)
     - ``/api/web/prompt/``
     - ``PromptApiWebReverseNames``
   * - LLMHosts
     - ``/api/web/llmhost/``
     - ``LLMHostApiWebReverseNames``
   * - LLMHost Computes
     - ``/api/web/llmhost/compute/``
     - ``LLMHostApiWebReverseNames``
   * - LLM Tools
     - ``/api/web/llmtool/``, plus ``listview/extensions/``
     - ``PluginApiWebReverseNames``
   * - MCPClients
     - ``/api/web/mcpclient/``
     - ``MCPClientApiWebReverseNames``
   * - Orchestrators
     - ``/api/web/orchestrator/``
     - ``OrchestratorApiWebReverseNames``
   * - Providers
     - ``/api/web/provider/``, plus ``reports/usage/<id>/``, for its usage reports
     - ``ProviderApiWebReverseNames``, ``ProviderReportsApiWebReverseNames``
   * - Proxies
     - ``/api/web/proxy/``, plus ``passthrough/<name>/<path>``, for the Prompt Passthrough, and
       ``reports/usage/<id>/`` and ``reports/history/<id>/``, for its usage reports
     - ``ProxyApiWebReverseNames``, ``ProxyReportsApiWebReverseNames``
   * - Secrets
     - ``/api/web/secret/``
     - ``SecretApiWebReverseNames``
   * - Vector Searches
     - ``/api/web/vectorsearch/``
     - ``VectorsearchApiWebReverseNames``
   * - Vector Stores
     - ``/api/web/vectorstore/``
     - ``VectorstoreApiWebReverseNames``

A resource family's endpoints are mounted only while the platform enables it, e.g. with
``SMARTER_APP_GUARDRAIL_ENABLE``. See :ref:`Turning resource types off <sam-app-feature-flags>`.

Each list's console page stays at its own path (``/guardrail/``, ``/secret/``, ...). Its view class
is named after its list api's, e.g. ``GuardrailListView`` for ``GuardrailListApiView``, which is how
:func:`~smarter.apps.core.account.api.web.listview.registry.listview_registry` pairs them.

The session
-----------

``GET /api/web/session/`` tells the console who is using it and how the platform is set up, in one
call: the signed-in user, the account the console acts for, the platform's branding, which ways to
sign in are offered, which optional features are on, the languages, the state of the welcome dialog
and the onboarding hints, and the sidebar's links and badge counts. A visitor who isn't signed in gets
the same response with ``user``, ``account``, ``onboarding``, ``welcome``, ``badges`` and ``sidebar`` set
to ``null``, which is all that the sign-in pages need.

The sidebar's links are the urls of the server-rendered sidebar's
(:func:`~smarter.apps.backoffice.console.context_processors.sidebar_context`). The backend decides which the user
has: a link that the platform has turned off, e.g. Proxies, or that the user may not use, e.g. the
Terminal and Infrastructure Resources for a superuser only, Account and Users for staff and superusers, and
the Django admin for staff, is ``null``.
The console decides the sections, their order, the labels and the icons. It is the one GET of this api, so that the console can call it
before it has a CSRF token, and it sets the CSRF cookie. It is never cached.

The single-page console (:doc:`ADR-035 </adr/035-single-page-app>`) calls it when it starts, and
again after the user signs in, signs out or changes profile. Its response is
:class:`~smarter.apps.backoffice.console.session.contract.ConsoleSession`, whose JSON Schema,
``console-session.schema.json``, is generated by ``manage.py export_console_session_schema``. A test
fails if the committed copy is out of date.

Signing in
----------

The console's sign-in pages call the account api, under ``/api/web/account/``. Signing in, signing out
and activating an account answer with the new session, so that the console needn't ask for it again. A refused
request answers with :class:`~smarter.apps.core.account.api.web.contract.AccountErrors`: a message for the
whole form, and the messages of each field, which the console shows beside it.

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Path
     - Does
   * - ``login/``
     - Signs in with an email address and password. An unknown address and a wrong password get the
       same answer, so that it doesn't reveal which addresses have accounts. The right password of an
       account that isn't activated yet gets ``403``, and a message that says so.
   * - ``logout/``
     - Signs out. The console's sign-out, and the user menu's **Sign Out**, call it.
   * - ``register/``
     - Creates an inactive user, and emails them a link to activate their account, while the
       ``ENABLE_ACCOUNT_REGISTRATION`` switch is on; otherwise ``404``. The password must pass Django's
       password validators.
   * - ``activate/<uidb64>/<token>/``
     - Activates the account of an emailed link, and signs its user in. Signing in uses the link up.
   * - ``activation-resend/``
     - Emails a new activation link, and answers the same whether or not the address has an account
       that is waiting to be activated.
   * - ``password-reset-request/``
     - Emails a password reset link, and answers the same whether or not the address has an account.
   * - ``password-reset/<uidb64>/<token>/``
     - ``GET`` checks an emailed link; ``POST`` sets the new password, which must pass the validators.
   * - ``profile-image/``
     - The user menu's profile image: ``POST`` uploads the signed-in user's own image, a multipart form;
       ``DELETE`` removes it. See :doc:`smarter-console/views/authentication/profile_image`.
   * - ``data-export/``
     - The user menu's **Download My Data**: ``GET`` says where the link goes and how many exports are left
       today; ``POST`` starts an export, or returns the one in progress. See
       :doc:`smarter-console/views/authentication/data_export`.
   * - ``data-export/<id>/``
     - ``GET`` an export's progress, which the dialog polls.
   * - ``account-editor/``
     - The Account page's, for staff and superusers: ``GET`` answers with the user's own account, or the one whose
       number is ``account``, and which of its fields they may not change, with a note that says why; ``POST`` saves it.
       See :ref:`The Account page <account-page>`.
   * - ``shared-in-use/``
     - What the Account page shows before ``useSharedResources`` is turned off: ``GET`` with ``account`` answers with the
       shared resources that the account, and those under it, use now, and whether each would stop working. It names
       only the resources that the user may read, and counts the others.
   * - ``sharing-map/``
     - The sharing diagram of the Account and Add New Account pages: ``GET`` with ``account``, or without it for a new
       one, and the form's ``parent``, ``shareScope`` and ``useSharedResources`` answers with whose resources the
       account could use, and who could use its own. Nothing is saved. Settings that the user couldn't save get a 400,
       and accounts that they can't open aren't named.
   * - ``user-editor/``
     - The Users page's, for staff and superusers: ``GET`` answers with the signed-in user, or the one whose id is
       ``user``, and which of their fields may not be changed; ``POST`` saves them. See
       :ref:`The Users page <users-page>`.
   * - ``user-accounts/``
     - The accounts of the user on the Users page: ``GET`` with ``user`` and ``account`` counts what removing the user from
       the account would delete, or says why they can't be removed; ``POST`` adds them to an account, or removes them, and
       answers with the user. Removing someone who owns anything there is refused without ``deleteOwned``. See
       :ref:`Adding a user to an account, and removing them <user-accounts>`.
   * - ``user-permission-map/``
     - The permissions diagram of the Users page: ``GET`` with ``user``, ``account`` and the form's ``role``,
       ``isActive``, ``isAccountAdmin`` and ``isTest`` answers with the user's accounts, whether they manage every
       resource in each, and what they may and may not do, and why. Nothing is saved. Settings that the user couldn't
       save get a 400, and accounts that they can't open aren't named. See :ref:`The Users page <users-page>`.
   * - ``find-users/``
     - The users that the Users page suggests as the user types: ``POST`` with ``text`` answers with at most 20 whose
       name, username or email address matches. It saves nothing, and is a ``POST`` so that names and addresses stay out
       of urls, which servers log.
   * - ``administered-accounts/``
     - The accounts that these pages suggest as the user types: ``GET`` with ``q``, part of a company name or
       the start of an account number. It answers with at most 20 of the accounts that the user administers: any
       account for a superuser, and the ones that they belong to for staff. With ``toOpen=true``, as the Account page
       sends, staff also get the accounts under theirs.
   * - ``new-accounts/``
     - The Add New Account page's, for staff and superusers: ``GET`` lists the choices of its fields, e.g. the time
       zones, and what a new one starts with; ``POST`` checks up to 50 accounts, or creates them with
       ``manage.py create_account``. See :ref:`The Add New Account page <add-accounts-page>`.
   * - ``regions/``
     - The regions that the Add New Account page suggests: ``GET`` with ``country``, an ISO 3166 code, answers with that
       country's states, provinces and other regions, from ISO 3166-2.
   * - ``new-users/``
     - The Add New User page's, for staff and superusers: ``GET`` names the account that the page starts with;
       ``POST`` checks up to 50 users, or adds them to an account with ``manage.py create_user``. See
       :ref:`The Add New User page <add-users-page>`.
   * - ``user-profiles/``
     - ``GET`` lists the user's profiles, one per account, and which one the console acts as.
   * - ``user-profiles/select/``
     - ``POST`` chooses the profile that the console acts as, for the rest of the session. See
       :doc:`react-integration/dashboard-user-menu`.

Signing in, signing up and asking for an activation or password reset link are limited to ten a
minute per IP address, by :class:`~smarter.lib.django.throttling.SmarterCredentialsRateThrottle`, on top
of the api's general rate limits. Every ``POST`` needs the CSRF token that the session api sets. Social
sign-in stays a redirect flow, through ``/social-auth/``. The emailed links keep their paths, which the
console serves: ``/account/activate/<uidb64>/<token>/`` and ``/password-reset-link/<uidb64>/<token>/``.

A user who signs up with a password proves that the email address is theirs by following the activation
link (:mod:`smarter.apps.core.account.auth.activation`). Users that social sign-in creates are inactive too, but an
administrator activates them, and they can't ask for an activation link: see
:func:`smarter.apps.core.account.auth.pipeline.create_user`. The pipeline sends them to ``/account/inactive/`` meanwhile, which the console
serves, as it does ``/account/already-associated/``, for a social account that belongs to another user.

The other endpoints
-------------------

.. list-table::
   :header-rows: 1
   :widths: 45 55

   * - Path
     - Does
   * - ``/api/web/console/my-resources/``, ``service-health/``, ``charges/``, ``budgets/``,
       ``budgets/<record locator>/series/``, ``activity/``, ``getting-started/``,
       ``quick-actions/``, ``search/``, ``doodles/``, ``blog-posts/``, ``announcements/``,
       ``slack-activity/``
     - The dashboard's widgets, and its global search. See :doc:`Dashboard <react-integration/dashboard>`.
   * - ``/api/web/console/resource/<kind>/<record locator>/``, ``resource/<record locator>/``
     - A resource's manifest, hierarchy and dependents, for a list row's detail, and for the console's
       manifest pages, which know only the record locator: the kind is then the resource's own. See
       :doc:`Resource Detail <smarter-console/resource_detail>`.
   * - ``/api/web/console/diagrams/<record locator>/prompt-path/``, ``budgets/``, ``change-reach/``
     - The diagrams that explain a resource: what happens to a prompt of an LLMClient or a Proxy, which budget stops
       it first, and what a change to any resource reaches. A ``POST`` to ``prompt-path/`` tries a text on the
       guardrails. See :doc:`Diagrams of a Resource <smarter-console/diagrams>`.
   * - ``/api/web/console/welcome/``, ``welcome/dismiss/``, ``onboarding/seen/``
     - The welcome card and the onboarding tour.
   * - ``/api/web/console/logs/stream/``
     - The user's server log stream, when ``SMARTER_APP_CONSOLE_SERVER_LOGS_ENABLE`` is true.
       The server ends the stream when Redis is lost, or when the server stops; the browser then
       reconnects. See :mod:`smarter.apps.backoffice.console.views.terminal_emulator.api.streams`.
   * - ``/api/web/console/terminal/ticket/``
     - A one-time ticket that opens the Terminal's WebSocket.
   * - ``/api/web/prompt/llm-clients/<hashed_id>/manifest/``, ``architecture/``, ``deployment/``,
       ``deployment/api-keys/create/``, ``attach/`` and ``detach/``
     - The Prompt Engineer's Workbench's Manifest, Architecture and Deployment tabs, and the
       Deployment tab's api key actions. The workbench's chat reads its configuration from the
       public api, ``/api/v1/llm-clients/<hashed_id>/config/``, as Smarter Chat does on any page.
   * - ``/api/web/appbuilder/projects/<hashed_id>/events/``
     - What happens to an app while its owner has it open in App Builder, as Server-Sent Events. See
       :doc:`ADR-055 </adr/055-live-events>`.
   * - ``/api/web/llmtool/extensions/``
     - The Extensions console: ``list/``, ``registry/``, ``check-updates/``, ``install/``,
       ``upload/`` and ``accounts/``, then each extension's ``<slug>/``, with its ``enable/``,
       ``disable/``, ``update/``, ``rollback/``, ``configure/``, ``availability/`` and
       ``uninstall/``. Those six fixed names are reserved, so no extension's slug can be one of
       them.

Not yet in the web console api
------------------------------

One console endpoint remains beside its page: the Terminal's WebSocket, ``ws/terminal/``.
The workbench's chat uses the public api, ``/api/v1/llm-clients/<hashed_id>/config/`` and
``prompt/``, which a deployed LLMClient's own host serves too.

Adding an endpoint
------------------

1. Write the view, e.g. a :class:`~smarter.apps.core.account.api.web.listview.views.SmarterListApiView` subclass or a
   ``SmarterAuthenticatedNeverCachedWebView`` that returns JSON.
2. Route it in the app's ``api/web/urls.py``, named through its ``<App>ApiWebReverseNames`` class.
   An app that has none yet copies ``smarter/apps/backoffice/guardrail/api/web/urls.py``, and adds itself to
   :mod:`smarter.apps.backoffice.api.web.urls`, behind the same feature flag as its page, if it has one.
3. Reverse the url in the page's view, and pass it to the React app in its root element's
   attributes.
4. Test it through the class, and assert its path once. A resource list's tests get all five
   endpoints from :class:`~smarter.tests.resource_views.ResourceViewsTestMixin`, given
   ``web_reverse_names``.

Technical Reference
-------------------

.. automodule:: smarter.apps.backoffice.api.web
    :members:

.. automodule:: smarter.apps.backoffice.api.web.const
    :members:

.. automodule:: smarter.apps.backoffice.api.web.urls
    :members:
    :undoc-members:

.. automodule:: smarter.apps.backoffice.console.session.contract
    :members:

.. automodule:: smarter.apps.backoffice.console.session.views
    :members:

.. automodule:: smarter.apps.core.account.api.web.contract
    :members:

.. automodule:: smarter.apps.core.account.api.web.views
    :members:

.. automodule:: smarter.apps.core.account.auth.sign_in
    :members:

.. automodule:: smarter.apps.core.account.auth.activation
    :members:

.. automodule:: smarter.apps.core.account.auth.password_reset
    :members:

.. automodule:: smarter.apps.core.account.auth.email_links
    :members:
