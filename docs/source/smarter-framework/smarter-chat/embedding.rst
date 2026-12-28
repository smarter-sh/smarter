Embedding Smarter Chat
======================

This guide is for developers who want to add a Smarter chatbot to their own website or
application, with the `@smarter.sh/ui-chat <https://www.npmjs.com/package/@smarter.sh/ui-chat>`__
npm package. You need a deployed :doc:`LLMClient <../../smarter-resources/smarter-llmclient>`. You
don't need to know anything about Smarter's backend.

The package can be used two ways:

- **The embed script**, one ``<script>`` tag, for any web page: WordPress, Drupal, Shopify,
  Squarespace, Wix, Webflow, SharePoint, a documentation site, or a server-rendered or static html
  page. It needs no build, and includes React. See `The Embed Script`_.
- **The React component**, ``SmarterChat``, for a React 19 application built with a bundler, such
  as Vite, webpack, Rollup or Next.js. See `Installation`_.

For several platforms, a plugin writes the embed script's tag for you, from a settings screen:
:doc:`WordPress </smarter-framework/smarter-integrations/smarter-wordpress>`, :doc:`Drupal </smarter-framework/smarter-integrations/smarter-drupal>`,
:doc:`Shopify </smarter-framework/smarter-integrations/smarter-shopify>`, :doc:`Google Tag Manager </smarter-framework/smarter-integrations/smarter-gtm>`, and
:doc:`Docusaurus, MkDocs, Sphinx and VitePress </smarter-framework/smarter-integrations/smarter-docs-sites>`.


Before You Start
----------------

Smarter Chat runs in your visitors' browsers and talks directly to the Smarter platform. Check
these three things first, because each of them fails in the browser rather than in your build.

**1. The LLMClient is deployed.** Deploy it with ``smarter deploy llmclient <name>``, or from the
web console. A deployed LLMClient has its own host:

.. code-block:: text

  https://<name>.<account-number>.api.<smarter-domain>/

for example ``https://stackademy.3141-5926-5359.api.example.com/``, or the verified
:doc:`custom domain <../../smarter-resources/smarter-custom-domain>` that you gave it. This url is the
``apiUrl`` that you pass to the component.

**2. Your site's origin is allowed.** Requests from your page to Smarter are cross-origin, and are
sent with credentials, so the origin must be allowed explicitly; a wildcard is not allowed. List it
in the LLMClient's manifest, and apply it again:

.. code-block:: yaml

  spec:
    config:
      prompt:
        allowedOrigins:
          - https://www.example.com
          - http://localhost:5173   # your development server

An origin is a scheme, a host and an optional port, without a path. The chat calls one host only,
the LLMClient's (see :doc:`The Chat API Contract <api-contract>`). A platform operator can also
allow an origin for every LLMClient, in ``CORS_ALLOWED_ORIGINS`` or ``CORS_ALLOWED_ORIGIN_REGEXES``.

**3. The browser can authenticate, if the LLMClient requires it.** An LLMClient requires
authentication when it has at least one active :doc:`api key <../../smarter-platform/system-administration/accounts-and-access/api-keys>`
attached. Then pass that key to the component as ``apiKey``, which it sends as
``Authorization: Token <apiKey>``. The LLMClient refuses every other key, including its owner's. A deployed LLMClient without api keys is public: anyone who can
reach its host can chat with it, without an ``apiKey``, and every prompt is charged to the
LLMClient's owner. Give a public LLMClient a :doc:`budget <../../smarter-resources/smarter-budget>`
if that matters to you.

.. warning::

  An ``apiKey`` in a web page is public: anyone who can view the page can read it, and use it. Use
  a key that is dedicated to this page, and revoke it if it is abused. Your web console login
  doesn't help here: the Smarter session cookie is ``SameSite=Lax``, so browsers don't send it with
  requests from other sites.

What the page receives is the public configuration: the LLMClient's name, welcome message, example
prompts, model and system prompt, but not, for example, its owner's profile or the session's
diagnostic histories, which only the workbench sees.


The Embed Script
----------------

``dist/embed.js`` is a single classic script that includes React, React DOM, Smarter Chat and its
css. It renders each chat in its own `Shadow DOM
<https://developer.mozilla.org/en-US/docs/Web/API/Web_components/Using_shadow_DOM>`__, so the
site's css can't change the chat, and the chat's css can't change the site. Add it to a page:

.. code-block:: html

  <script src="https://cdn.jsdelivr.net/npm/@smarter.sh/ui-chat@1/dist/embed.js"
    data-chatbot="https://stackademy.3141-5926-5359.api.example.com/" async></script>

That adds a **launcher**: a chat button in a corner of the page, which opens the chat in a panel
(the whole screen, on a phone). The chat, and its first request to the LLMClient, load only when the
visitor opens it. Its session cookie is for the whole site (path ``/``), so the conversation follows
the visitor from page to page.

To put the chat in the page instead, use the ``<smarter-chat>`` element, on any page that loads the
script. It fills its width, and is 600px high unless you say otherwise:

.. code-block:: html

  <smarter-chat chatbot="https://stackademy.3141-5926-5359.api.example.com/" height="70vh"></smarter-chat>

The element's attributes, the script tag's ``data-`` attributes, and the properties of
``window.SmarterChatConfig`` (camelCase, e.g. ``apiKey``) are the same options:

.. list-table::
   :header-rows: 1
   :widths: 25 20 55

   * - Option
     - Default
     - Description
   * - ``chatbot``
     - (required)
     - The deployed LLMClient's url.
   * - ``api-key``
     -
     - A Smarter api key, for LLMClients that require one. It is public in the page.
   * - ``mode``
     - ``launcher`` or ``inline``
     - ``launcher`` is the script tag's default; ``inline`` is the element's.
   * - ``position``
     - ``bottom-right``
     - The launcher's corner: ``bottom-right`` or ``bottom-left``.
   * - ``open``
     - ``false``
     - Start with the launcher open.
   * - ``label``
     - ``Chat``
     - The launcher's accessible name.
   * - ``color``
     - ``#ff5733``
     - The launcher button's color.
   * - ``width``, ``height``
     - ``400px``, ``600px``
     - The launcher's panel, or the inline chat (``100%``, ``600px``). Any css length.
   * - ``z-index``
     - ``2147483000``
     - The launcher's stacking order.
   * - ``session-cookie-name``
     - one per chatbot host
     - The cookie that keeps the chat session.
   * - ``cookie-path``
     - ``/``
     - The session cookie's path.
   * - ``stream-progress``
     - ``true``
     - Display a running prompt's progress.
   * - ``profile-consent``
     - ``false``
     - Whether the visitor agreed to a profile. See `Profiles`_.
   * - ``debug``
     - ``false``
     - Log to the browser console.
   * - ``language``
     - the page's
     - The language of the chat's own text: ``en``, ``es`` or ``fr``, or a regional variant of one,
       e.g. ``es-MX``. By default, the page's ``<html lang>``, or else the browser's language.
   * - ``target``
     -
     - The script tag and ``window.SmarterChatConfig`` only: the css selector of an element in which
       to render the chat inline.

Where a script tag's attributes can't be set, as in a tag manager, set ``window.SmarterChatConfig``,
an object or an array of them, before the script runs. A chatbot is added once per page, however
many times the script runs:

.. code-block:: html

  <script>
    window.SmarterChatConfig = { chatbot: "https://stackademy.3141-5926-5359.api.example.com/", position: "bottom-left" };
  </script>
  <script src="https://cdn.jsdelivr.net/npm/@smarter.sh/ui-chat@1/dist/embed.js" async></script>

Page scripts can open and close the launcher, e.g. from a "Chat with us" button, with
``SmarterChat.open()``, ``SmarterChat.close()`` and ``SmarterChat.toggle()``, add a chat with
``SmarterChat.mount(options)``, load it again with ``SmarterChat.restart()``, and listen for the element's ``smarter-chat-toggle`` event, whose
``event.detail.open`` says whether it opened. The site's css can style the launcher's parts:
``smarter-chat::part(launcher)``, ``::part(panel)`` and ``::part(chat)``. ``SmarterChat.version`` is
the version of the script that the page loaded.

``embed.js`` loads its other files from an ``embed/`` directory beside it: Mermaid, only when a
message has a diagram, and KaTeX's fonts, only when one has math. To host the script yourself, copy
``dist/embed.js`` and ``dist/embed/`` from the npm package together, anywhere. On a CDN url, pin a
version (``@1.0.3``) if you want to review changes before your visitors see them; ``@1`` follows the
latest 1.x release. CDN ranges such as ``@1`` and ``@1.0`` only follow releases with npm's
``latest`` dist-tag, never an ``alpha`` or ``beta`` prerelease.

A site with a Content Security Policy must allow the script's origin in ``script-src`` (and
``https://fonts.googleapis.com`` in ``style-src``, if the LLMClient's styles use a Google font), and
the LLMClient's host in ``connect-src``. The chat's own css is a constructable stylesheet, which
``style-src`` doesn't restrict, but KaTeX's font rules (added to the page's head) and Mermaid
diagrams' styles are ``<style>`` elements, which need ``'unsafe-inline'`` in ``style-src``; without
it, math falls back to the browser's fonts, and diagrams lose their colors.


Signed-in Users
---------------

If your application signs its users in, the chat can know them too. Each user then finds their own
conversation on every device, and nobody else can open it. It takes three steps.

**1. Tell the LLMClient how to verify your users.** Set
:doc:`spec.config.authentication <../../smarter-resources/smarter-llmclient>` in its manifest, with a
:doc:`Secret <../../smarter-resources/smarter-secret>` of at least 32 characters, such as the output of
``openssl rand -hex 32``, that only Smarter and your backend know:

.. code-block:: yaml

  spec:
    config:
      authentication:
        mode: optional
        secret: stackademy_chat_signing_secret

**2. Give the page a token.** Add an endpoint to your backend that returns a JSON Web Token for the user who
is signed in to your application. Sign it with the same secret and the ``HS256`` algorithm. ``sub`` is the
user's id, up to 255 characters, which must never change, and ``exp`` is when the token expires, at most an
hour from now. This is Django, with `PyJWT <https://pyjwt.readthedocs.io/>`__:

.. code-block:: python

  import time

  import jwt
  from django.conf import settings
  from django.contrib.auth.decorators import login_required
  from django.http import JsonResponse


  @login_required
  def chat_token(request):
      claims = {
          "sub": str(request.user.pk),
          "exp": int(time.time()) + 300,
      }
      token = jwt.encode(claims, settings.CHAT_SIGNING_SECRET, algorithm="HS256")
      return JsonResponse({"token": token})

.. warning::

  Sign tokens on your server only. Anyone who has the secret can chat as any of your users, so it must never
  reach a web page.

**3. Pass the token to the chat.** ``getUserToken`` returns the token, or ``null`` if nobody is signed in:

.. code-block:: tsx

  async function getUserToken() {
    const response = await fetch("/chat-token/");
    if (!response.ok) return null;
    const { token } = await response.json();
    return token;
  }

  <SmarterChat
    key={user?.id ?? "anonymous"}
    apiUrl="https://stackademy.3141-5926-5359.api.example.com/"
    getUserToken={getUserToken}
  />

The ``key`` makes React load the chat again when the user changes, so that it shows the right conversation at
once. With the embed script, ``getUserToken`` is a property of ``window.SmarterChatConfig``, or of a
``<smarter-chat>`` element, and ``SmarterChat.restart()`` loads the chat again:

.. code-block:: html

  <script>
    window.SmarterChatConfig = {
      chatbot: "https://stackademy.3141-5926-5359.api.example.com/",
      getUserToken: async () => {
        const response = await fetch("/chat-token/");
        return response.ok ? (await response.json()).token : null;
      },
    };
  </script>

Call ``SmarterChat.restart()`` after a user signs in or out without a page load.

The chat calls ``getUserToken`` before each request. If your backend is slow, keep the token until it is about
to expire. When Smarter refuses a token, the chat calls the function once more, with ``{ refresh: true }``, and
tries again with the new one.

If your users already sign in with an OpenID Connect provider, such as Auth0, Okta, Entra ID or Keycloak, you
can skip the endpoint. Set ``issuer`` and ``audience`` in the manifest instead of ``secret``, and return the
provider's ID token from ``getUserToken``. Smarter accepts the provider's public key signatures (RS, PS, ES and
EdDSA).


Profiles
--------

An LLMClient with :doc:`visitor profiles <../../smarter-resources/smarter-llmclient>` learns what each visitor
likes from their likes and dislikes, and one with memory keeps the facts that they tell it, but only once your page
says that the visitor agreed. One consent covers both. Ask them in whatever
way suits your site, such as your privacy settings or a line in your cookie banner, and pass the answer as
``profileConsent``:

.. code-block:: tsx

  <SmarterChat
    apiUrl="https://stackademy.3141-5926-5359.api.example.com/"
    profileConsent={visitorAgreed}
  />

The chat then keeps a random id in a cookie named ``smarter_visitor``, for your whole site, sends it with each
request, and shows a **Forget me** button in its header, which deletes the visitor's profile and remembered facts
at once and replaces the id. Without ``profileConsent`` the chat sends no id and offers nothing to forget, and Smarter profiles
nobody, signed in or not. Signing in is not consent; a signed-in user who agrees has one profile, which follows
them to every device where they agree.

With the embed script, set ``profile-consent`` on the ``<smarter-chat>`` element, or ``profileConsent`` in
``window.SmarterChatConfig``. A page that asks after the chat has loaded sets the attribute then, and the chat
starts sending the id with its next request:

.. code-block:: javascript

  document.querySelector("smarter-chat").setAttribute("profile-consent", "true");

Setting it to ``false`` stops the id, and leaves the profile to the LLMClient's retention period. To delete it at
once, the visitor uses **Forget me**.


Installation
------------

.. code-block:: console

  npm install @smarter.sh/ui-chat

``react`` and ``react-dom`` 19 are peer dependencies. ``katex``, which typesets math, and
``mermaid``, which draws diagrams, are installed with the package.


Quick Start
-----------

.. code-block:: tsx

  import { createRoot } from "react-dom/client";
  import { SmarterChat } from "@smarter.sh/ui-chat";
  import "@smarter.sh/ui-chat/dist/ui-chat.css";
  import "katex/dist/katex.min.css";

  createRoot(document.getElementById("chat")!).render(
    <div style={{ height: 600 }}>
      <SmarterChat
        apiUrl="https://stackademy.3141-5926-5359.api.example.com/"
        apiKey={import.meta.env.VITE_SMARTER_API_KEY}
      />
    </div>,
  );

That's all. On its first render, the component fetches the LLMClient's configuration, displays its
welcome message and example prompts, and is ready to chat. The chat fills the height of its parent
element, so give the parent a height.

By default, the chat is in production mode: the conversation, as the LLMClient's users see it. The
Smarter web console's Prompt Engineer's Workbench imports the same component, turns on its Sandbox
mode / Production mode button with ``toggleMetadata``, and puts its own developer Console beside it,
with the props in *For a Page That Hosts the Chat*, below. See :doc:`Features <features>` and
:doc:`How the Web Console Hosts It <web-console-hosting>`.


Props
-----

Only ``apiUrl`` is required. The defaults suit a page that embeds one public LLMClient.

.. list-table::
   :header-rows: 1
   :widths: 25 15 60

   * - Prop
     - Default
     - Description
   * - ``apiUrl``
     - (required)
     - The LLMClient's url. The chat appends ``config/`` to it for its configuration.
   * - ``apiKey``
     - ``null``
     - A Smarter api key, sent as ``Authorization: Token <apiKey>``, for LLMClients that require
       authentication.
   * - ``getUserToken``
     - ``null``
     - A function that returns your signed-in user's token, or ``null`` if nobody is signed in. See
       `Signed-in Users`_.
   * - ``fetch``
     - ``null``
     - A function that sends every request of the chat, with the parameters and the result of the browser's
       ``fetch()``, for a page that can't send them itself, e.g. a webview in an editor. Its host then adds the api
       key, which the page never holds.
   * - ``profileConsent``
     - ``false``
     - Whether the visitor agreed to let the LLMClient learn what they like. See `Profiles`_.
   * - ``streamProgress``
     - ``true``
     - Display a running prompt's progress, streamed as Server-Sent Events. A platform that doesn't
       stream answers with JSON, and the chat shows a typing indicator instead.
   * - ``debugMode``
     - ``false``
     - Log to the browser console. The LLMClient's configuration can also turn it on.
   * - ``language``
     - ``null``
     - The language of the chat's own text: ``en``, ``es`` or ``fr``, or a regional variant of one,
       e.g. ``es-MX``. By default, the page's ``<html lang>``, or else the browser's language. See
       :doc:`Features <features>`.

   * - ``cookieDomain``
     - ``""``
     - The domain whose cookies the chat reads. Empty means the page's own domain. The chat reads a
       cookie only if the page's hostname is in this domain.
   * - ``sessionCookieName``
     - ``"session_key"``
     - The cookie in which the chat saves its chat session's key.
   * - ``sessionCookieExpiration``
     - one day
     - The session cookie's lifetime, in milliseconds. After it, the visitor starts a new chat.
   * - ``cookiePath``
     - the page's path
     - The path of the session and debug cookies. ``"/"`` keeps one chat session as the visitor moves
       from page to page.
   * - ``csrfCookieName``
     - ``"csrftoken"``
     - The name of a Django CSRF cookie, whose value is sent as the ``X-CSRFToken`` header. Only the
       web console needs it.
   * - ``csrftoken``
     - ``null``
     - A CSRF token to send instead of the cookie's value.
   * - ``debugCookieName``, ``debugCookieExpiration``
     - ``"debug"``, one day
     - The cookie in which the chat saves the LLMClient's debug mode.
   * - ``smarterRequestId``
     - ``""``
     - An id of the page request, sent as the ``X-Smarter-RequestId`` header, which appears in
       Smarter's logs, for tracing.
   * - ``toggleMetadata``
     - ``false``
     - Show the Sandbox / Production mode switch, and start in sandbox mode, in which the thread
       also displays Smarter's system, tool and meta data messages.


For a Page That Hosts the Chat
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

These props let a page follow the chat, and add to it, as the web console's workbench does with its
developer Console.

.. list-table::
   :header-rows: 1
   :widths: 25 15 60

   * - Prop
     - Default
     - Description
   * - ``verbose``
     - ``false``
     - Fetch the configuration's diagnostic parts too, e.g. the chat session's tool calls, and again
       after each prompt. The platform sends them only to a user who may read the LLMClient.
   * - ``onConfig``
     -
     - Called with the configuration each time it loads.
   * - ``onNewChat``
     -
     - Called when the user starts a new chat.
   * - ``onModeChange``
     -
     - Called with ``true`` in sandbox mode, and ``false`` in production mode, when the chat starts
       and when the user switches.
   * - ``reloadKey``
     -
     - Reload the configuration when it changes, e.g. after the page changed the LLMClient's
       manifest. The chat session continues.
   * - ``headerActions``
     -
     - Buttons that the page adds to the chat's header, after its own. ``HeaderButton``, which the
       package exports too, looks like the chat's own buttons.


Recipes
-------

A floating chat widget
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: tsx

  import { useState } from "react";
  import { SmarterChat } from "@smarter.sh/ui-chat";

  export function ChatWidget() {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button className="chat-launcher" onClick={() => setOpen(!open)}>
          Chat with us
        </button>
        {open && (
          <div style={{ position: "fixed", right: 24, bottom: 80, width: 400, height: 600, zIndex: 1000 }}>
            <SmarterChat apiUrl="https://support.3141-5926-5359.api.example.com/" apiKey={apiKey} />
          </div>
        )}
      </>
    );
  }

Closing the widget unmounts the chat, but not its session: the session's key is in a cookie, so the
conversation is restored when the widget opens again.

Next.js
~~~~~~~

The component uses browser apis (cookies, ``localStorage``, ``EventSource``), so render it on the
client only:

.. code-block:: tsx

  "use client";
  import dynamic from "next/dynamic";
  import "@smarter.sh/ui-chat/dist/ui-chat.css";
  import "katex/dist/katex.min.css";

  const SmarterChat = dynamic(() => import("@smarter.sh/ui-chat").then((m) => m.SmarterChat), { ssr: false });

  export default function Chat() {
    return (
      <div style={{ height: "80vh" }}>
        <SmarterChat
          apiUrl={process.env.NEXT_PUBLIC_SMARTER_LLMCLIENT_URL!}
          apiKey={process.env.NEXT_PUBLIC_SMARTER_API_KEY}
          />
      </div>
    );
  }

Several chatbots on one site
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The chat saves its session's key in a cookie for the page's path, so two LLMClients on two pages,
``/sales/`` and ``/support/``, keep separate sessions. Two chats on the same page must use different
cookies:

.. code-block:: tsx

  <SmarterChat apiUrl={salesUrl} apiKey={apiKey} sessionCookieName="sales_session_key" />
  <SmarterChat apiUrl={supportUrl} apiKey={apiKey} sessionCookieName="support_session_key" />

Styling
-------

Import ``@smarter.sh/ui-chat/dist/ui-chat.css`` (or its alias, ``@smarter.sh/ui-chat/style.css``)
once. It contains the component's own css, and that of
`chatscope <https://github.com/chatscope/chat-ui-kit-react>`__, the chat UI kit that it is built on.

Import ``katex/dist/katex.min.css`` too. It's the stylesheet and fonts of math in the LLM's
responses, and is left out of ``ui-chat.css`` so that your bundler emits KaTeX's fonts as separate
files, which browsers download only when an equation uses them. Without it, math is displayed twice:
as plain text, and as unstyled MathML.

The component's root element has the class ``SmarterChat``, and its parts have stable class names
prefixed ``smarter-chat-``, for example:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Class
     - Element
   * - ``.smarter-chat-message-list``
     - The thread.
   * - ``.smarter-message``, ``.smarter-error-message``, ``.system-message``
     - Smarter's notes, errors, and system and tool messages.
   * - ``.smarter-progress-message``
     - A step of a running prompt.
   * - ``.smarter-chat-code``
     - A code block, with its header and copy button.
   * - ``.smarter-chat-image``
     - An image in a message.

Override them from your own stylesheet, loaded after ``ui-chat.css``.


Bundling Notes
--------------

- **Mermaid** is imported only when a message first has a diagram, so your bundler splits it into
  separate chunks that are downloaded only then.
- **The UMD bundle**, ``dist/smarter-chat-library.umd.js``, expects ``React``, ``ReactDOM`` and
  ``jsxRuntime`` globals. It can't import Mermaid, and displays diagrams as code, unless the page
  maps ``mermaid`` to Mermaid's ES module with an import map, for example to
  ``https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.esm.min.mjs``. Prefer a bundler, or, without
  one, `The Embed Script`_, which includes React and loads Mermaid itself.
- **Production builds** of the component strip its ``console.debug`` calls.


What the Component Stores in the Browser
----------------------------------------

.. list-table::
   :header-rows: 1
   :widths: 35 15 50

   * - Name
     - Where
     - Contents
   * - ``session_key`` (``sessionCookieName``)
     - cookie
     - The chat session's key, for the page's path (or ``cookiePath``), ``SameSite=Lax``. The embed
       script's is ``smarter_chat_<chatbot host>``, for the path ``/``.
   * - ``debug`` (``debugCookieName``)
     - cookie
     - The LLMClient's debug mode.

The chat session itself, its messages, is stored by Smarter, not in the browser. Mention the session
cookie in your site's cookie notice if you have one.


Troubleshooting
---------------

Open the browser's developer tools, and look at the console and the network tab.

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Symptom
     - Cause and fix
   * - "blocked by CORS policy" in the console
     - Your origin isn't in the LLMClient's ``allowedOrigins``. See `Before You Start`_. Origins must
       match exactly, including the scheme and port.
   * - The header reads "Smarter Chat is not available", with "LLMClient not found."
     - ``apiUrl`` is wrong, or the LLMClient isn't deployed.
   * - "blocked by CORS policy" from an origin in ``allowedOrigins``
     - The LLMClient was deployed before its Ingress stopped using Traefik's CORS middleware, which
       answers preflight requests itself. Deploy it again.
   * - "Forbidden. Please provide a valid API key.", or an http 401 or 403
     - The LLMClient has an api key, and ``apiKey`` is missing, wrong, expired or revoked, or is a key that isn't attached to
       the LLMClient.
   * - "Please sign in to chat."
     - The LLMClient's ``authentication.mode`` is ``required``, and ``getUserToken`` is missing, or
       returned ``null``. See `Signed-in Users`_.
   * - "Your sign-in is not valid", or "could not be verified"
     - The token was signed with another secret or algorithm, lacks ``sub`` or ``exp``, is valid for more
       than an hour, or names another audience. "Could not be verified" means that the LLMClient's Secret
       is missing, or that Smarter can't read the identity provider's keys. Smarter's log says which.
   * - "Unexpected response from the Smarter api (http ...)", with another status
     - The response wasn't JSON, for example a proxy's html error page, or a server error. The
       message includes the start of the response.
   * - The chat never leaves "Configuring workbench..."
     - The configuration request is pending. Check that ``apiUrl`` is reachable from the browser.
   * - A blank area where the chat should be
     - The parent element has no height. Give it one.
   * - Math is shown twice, as text and as unstyled symbols
     - ``katex/dist/katex.min.css`` isn't imported.
   * - The prompt's progress never appears, only a typing indicator
     - A proxy in front of Smarter buffers the response, or ``streamProgress`` is ``false``. See
       :doc:`The Chat API Contract <api-contract>`.
   * - Every reload starts a new chat
     - The browser blocks the session cookie, or ``cookieDomain`` doesn't contain the page's hostname.


Versions
--------

The package is released with Smarter's web console,
`smarter-sh/smarter-console <https://github.com/smarter-sh/smarter-console>`__, and has the console's
version, 1.x, which follows `semantic versioning <https://semver.org>`__. The console's
`changelog <https://github.com/smarter-sh/smarter-console/blob/main/CHANGELOG.md>`__ lists its
releases. The 0.x versions were the Smarter platform's, when the package was published from the
Smarter repository: Smarter's
`changelog <https://github.com/smarter-sh/smarter/blob/main/changelogs/CHANGELOG.md>`__ lists them,
and releases up to 0.16.2, before the package's version became the platform's, are in the package's
`own changelog <https://github.com/smarter-sh/smarter-console/blob/main/packages/smarter.sh-chat/CHANGELOG.md>`__.
``npm install @smarter.sh/ui-chat`` installs the latest release from smarter-console's ``main`` branch;
prereleases are published with the ``alpha`` and ``beta`` dist-tags. It asks the platform for the current version of the api contract, and reads the previous one from
older platforms, so a new version of the package works with older Smarter platforms; when a feature
needs a newer platform, its release notes say so. Pin a minor version, ``~1.0.3``, if you want to
review changes before your visitors see them.
