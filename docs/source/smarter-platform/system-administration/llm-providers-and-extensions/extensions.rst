.. index:: ! Smarter Extension, ! Extension

Smarter Extensions
==================

A Smarter Extension is a Python package that adds tools to your platform's LLMs, much as a plugin adds
features to a WordPress site. The official *weather* Extension, for example, lets an LLM look up a
forecast. You install an Extension from the web console while the platform runs, without a redeploy,
and the platform's LLMClients can then use its tools, by listing it in their manifests'
``spec.extensions``.

This page is for platform administrators. To write an Extension of your own, see
:doc:`../../../smarter-framework/smarter-extensions`. To choose between an Extension, a Plugin and an
MCP server, see :doc:`../../../smarter-framework/extensibility`.

.. warning::

   An Extension is someone else's code, and nothing in Smarter reads that code to decide whether it is
   malicious. The sandbox described below keeps it away from your platform's credentials, but not from what
   your users' prompts send to its tools. Install only Extensions whose source you have reviewed, or whose
   publisher you trust.

Installing an Extension
-----------------------

You need to be a superuser.

1. In the web console, click **Extensions** in the sidebar's **Tools** section.
2. Click **Browse the registry**, and find the Extension. Its badge says who published it: see
   `Trust Badges`_.
3. Click **Details**, read its documentation, and follow its homepage to its source code. Review the
   code, unless you trust the publisher.
4. Click **Install**. The Extension is installed, disabled, and its page opens.
5. On the **Settings** tab, fill in what it needs, e.g. an API key.
6. On the **Availability** tab, choose which accounts may use it. Every account may, by default.
7. Click **Enable**.
8. Add the Extension's slug to each LLMClient that should use it, and apply the manifest:

   .. code-block:: yaml

       spec:
         extensions:
           - weather

To install one that isn't in the registry, see `Uploading an Extension`_. To install from a script, see
`Management Commands`_.

How Extensions Run
------------------

When your platform runs the tool worker, an Extension's code runs in a sandbox, a separate worker named
``smarter-worker-extensions``, and never in the app. To learn what tools an Extension has, Smarter imports it there when you install it, and saves their names,
descriptions and parameters. Each call that an LLM makes to one of its tools runs there too.

- The worker holds none of the platform's credentials: no database, no Secrets, no LLM provider keys, no
  cloud role and no Kubernetes token.
- A call brings only what its tool needs: the LLM's arguments, the Extension's own settings, and the
  account number, user id and LLMClient name of whoever called it.
- Each call runs in a new process, which is discarded afterwards, so nothing that one call leaves in memory
  reaches the next.
- Its container runs as an ordinary user, with a read-only file system and no Linux capabilities.
- With smarter-infrastructure's network policies, it can connect to public internet addresses, and not to
  private ones, such as your VPC.
- A call that runs too long is abandoned, after 30 seconds unless the Extension sets another limit, of at most
  5 minutes.

The sandbox doesn't stop a tool from sending what it was given to a public address. A malicious Extension
could leak the prompts' arguments and its own API keys, though not the platform's.

**The sandbox is part of the tool worker**, which is off by default: ``workerTools.enabled`` in the Helm chart
turns it on. Without it, only *Official* Extensions, which the Smarter team writes, can be installed, and they run
in the app. Any other Extension is refused, and one that was installed earlier is no longer offered to LLMs. See
:doc:`../../../smarter-framework/smarter-on-kubernetes/tool-worker` to turn the worker on.

What Smarter Checks, and What It Doesn't
----------------------------------------

Smarter checks that you get the Extension that its publisher released, and that it is well-formed:

- **The registry's signature.** The registry's index is signed, and Smarter refuses one that doesn't match the
  registry's public key.
- **The archive's sha256.** A download that differs from the signed index by a single byte is refused, so nobody
  can swap the file after its release was listed.
- **Who owns a name.** In the Smarter Extension registry, a slug belongs to the publisher that first used it, and a
  released version can't be changed.
- **The archive itself.** Smarter refuses one that is too large, that expands to more than 50 MB, or that has links
  or paths that would write outside its own directory.
- **The resources that it creates.** An Extension can ship manifests, but only of plugins, connections and Secrets,
  never of users or accounts. They can use only the Secrets and connections that the Extension itself ships, and
  can't change a resource that it didn't create.
- **Its libraries.** An Extension can't install any. Smarter refuses one that needs a library that the platform
  doesn't have.

None of these checks looks for malicious code. Neither Smarter nor the registry's automation scans an Extension's
source, and no badge but *Official* means that the Smarter team wrote it. These limit the damage instead:

- Only superusers can install an Extension, and a new one starts disabled.
- You can limit an Extension to the accounts that you choose.
- **Disable** withdraws its tools at once, in every pod. If you suspect an Extension, disable it, uninstall it, and
  change the API keys in its settings, which its code could read.

Managing Extensions
-------------------

Only superusers can manage Extensions. Account administrators choose which of their LLMClients
use the Extensions that are available to their account.

Everything that the Extensions page does can also be done by a program, with an api key, through the
REST api's ``/api/v1/extensions/`` routes, which the Smarter SDKs call: list the installed Extensions
and the registry, install from the registry or upload an archive, and enable, disable, configure,
update, roll back, change the availability of, or uninstall an Extension. As on the page, any user
may read the Extensions that their account may use, and only superusers may act on them. See
:doc:`../../../smarter-framework/smarter-api/api-contract`.

The Extensions Page
-------------------

In the web console, click **Extensions** in the sidebar's **Tools** section (``/extensions/``).
Every user sees it. A superuser manages Extensions there, and the link shows them a count of the
Extensions that have an update available. Everyone else sees the page read-only: the Extensions
that their account may use, and the registry, with no buttons, switches or install actions. An
Extension's page shows them its overview, tools, versions and resources, but not its settings,
its availability, or who installed each version. The page has two tabs.

**Installed** lists the installed Extensions:

- **Version**: the version that runs, and a newer, compatible version that the registry offers,
  if any.
- **Trust**: the publisher's badge: *Official Smarter Extension*, *Verified Publisher*,
  *Community*, or *Unverified* for an uploaded archive.
- **Source**: the Smarter Extension registry, or an uploaded archive.
- **Enabled**: whether LLMs are offered its tools. The switch enables or disables it.
- **Error**: whether the last install or update failed. Open the Extension to read the error.

Click an Extension's name to open its page. The buttons at the top of the page upload an archive,
and check the registry for updates.

The Django admin console's **LLMTool** › **Extensions** page lists the same Extensions,
read-only, with a **Manage in the console** link to each one's page.

Every user, superuser or not, sees the Extensions that their account may use on the
**Extensions** tab of the web console's **LLMTools** page (``/llm-tools/``), beside their own and
shared Tool Plugins. The tab is read-only for everyone: it lists each Extension's name, slug,
version, publisher, description, whether it is enabled, its trust badge and its source, so that
a prompt engineer knows which slugs an LLMClient's ``spec.extensions`` may list. A disabled
Extension is listed too, because an LLMClient may list it: its tools are offered once a
superuser enables it.

Installing from the Registry
----------------------------

**Browse the registry** lists every Extension in the Smarter Extension registry. Search them by
name, description or publisher, or filter by trust badge. Each card shows the newest version that
is compatible with your platform's Smarter version, and whether it is installed. **Details** shows
an Extension's documentation and its versions before you install it, and installs a version that
you choose.

**Install** downloads the archive, checks it against the sha256 in the registry's signed index,
and installs it:

1. Smarter checks that the Extension is compatible: its Python version, its Smarter version, and
   that every library it needs is installed on the platform. Extensions cannot install libraries.
2. Smarter checks that the Extension may run on your platform, and that it may create the SAM resources that it
   ships: see `How Extensions Run`_.
3. The sandbox imports the Extension's code, which proves that it loads, before anything is saved.
4. Smarter saves the version, creates the Extension's waffle switches, and applies the SAM resources that
   it ships.

A new Extension is installed **disabled**, and its page opens: configure its settings, then enable
it.

The registry's index is signed. Smarter verifies the signature with the registry's public key,
and refuses an index that doesn't match. Until the key is configured, the registry is disabled and
Extensions can only be uploaded. See `Configuring the Registry`_.

Trust Badges
~~~~~~~~~~~~

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - Badge
     - Meaning
   * - Official Smarter Extension
     - Published by the Smarter team.
   * - Verified Publisher
     - Published by an organization or developer that the Smarter team has vetted. The badge is about the
       publisher, not a review of each release.
   * - Community
     - Published to the registry by anyone else. Its release was checked by the registry's
       automation, not reviewed by the Smarter team.
   * - Unverified
     - Uploaded to this platform, not installed from the registry.

Uploading an Extension
----------------------

**Upload extension** installs a ``.zip`` archive from your computer, of at most 10 MB, for example
an Extension that your own team built, or one that isn't in the registry. An uploaded Extension is
badged *Unverified*, and is never updated from the registry, so that it can't be replaced by a
registry package that happens to have the same slug.

An Extension's Page
-------------------

An Extension's page (``/extensions/<slug>/``) shows its name, trust badge, version and state, with
its **Enable** or **Disable** button, and any error. Its tabs:

- **Overview**: its publisher, source, license, homepage, and documentation.
- **Tools**: its tools, by the names that the LLM sees (``ext_<slug>_<tool>``), with their
  descriptions and parameters.
- **Settings**: the form of its settings. See `Configuring an Extension`_.
- **Availability**: which accounts may use it. See `Availability`_.
- **Versions**: every version that was installed. See `Rolling Back`_.
- **Resources**: the SAM resources that it created, and its waffle switches
  (``ext_<slug>_<name>``), with whether each is on. Turn them on and off in **Django Waffle** ›
  **Switches**.

Configuring an Extension
~~~~~~~~~~~~~~~~~~~~~~~~

The **Settings** form is generated from the settings that the Extension declares. A setting may
have a default, which an empty field restores, and a required setting must have a value before
the Extension can be enabled. The page lists the required settings that are missing.

A secret setting, such as an API key, is stored in a :doc:`Secret <../../../smarter-resources/smarter-secret>`.
The form shows whether it is set, and the name of its Secret, never its value. Keep it, type a new
value, which Smarter saves in a Secret named ``extension_<slug>_<setting>``, choose one of the
platform administrator's Secrets, or clear it. Secret values are encrypted at rest, and are never
shown again.

Availability
~~~~~~~~~~~~

By default, every account may use an Extension. To restrict it, choose **Only these accounts may
use it**, select the accounts, and click **Save availability**. An LLMClient whose account may not
use an Extension can't list it, and an LLMClient that already lists it no longer offers its tools.

Enabling and Disabling
----------------------

**Enable** offers the Extension's tools to the LLMs of every LLMClient that lists it, from the
next prompt, in every pod. **Disable** withdraws them, just as quickly, which makes it the
Extension's kill switch. LLMClients that list a disabled Extension keep working without its tools,
and their chat shows that it is disabled. Both are on the Extension's page, and on the switch in
its row of the **Installed** tab.

Updates
-------

Like WordPress, Smarter knows when an update is available. Celery beat checks the registry once a
day, and records the newest compatible version of each Extension installed from the registry.
**Check for updates** on the Extensions page checks immediately.

When an update is available, the Extension's page says so, with an **Update to** button. An update
keeps the Extension's settings and its enabled state, applies the SAM
resources that the new version ships, and deletes those it no longer ships. If the new version
needs a setting that isn't configured, the Extension is disabled until it is.

Rolling Back
~~~~~~~~~~~~

Every version that was installed is kept. The **Versions** tab lists them, each earlier one with a
**Roll back to** button, which makes that version the one that runs again.

Uninstalling an Extension
-------------------------

**Uninstall**, at the bottom of the Extension's page, asks you to confirm, then
deletes the SAM resources and waffle switches that it created, its settings and its
versions, and removes it from every LLMClient that lists it. The Secrets of its secret settings
are kept.

When Something Goes Wrong
-------------------------

- **The install is refused**: the message says why, for example a library the platform doesn't
  have, an incompatible Smarter version, or a platform that has no sandbox to run it in. Nothing was saved.
- **The Extension was installed, but disabled, with an error**: a step after the install failed,
  for example applying a SAM resource that it ships. Read the error on its page.
- **A tool call fails**: the LLM is told what went wrong, and the chat goes on. The Extension's
  log messages start with ``smarter_extensions.<slug>``, and are switched on by the
  ``log_extension`` waffle switch.
- **The Extension's code no longer loads**, for example after a platform upgrade removed a library
  that it needs: its tools are skipped, and each chat says why. It can still be uninstalled.

Configuring the Registry
------------------------

Two settings, in your environment or Helm values, configure the registry:

.. list-table::
   :header-rows: 1
   :widths: 40 60

   * - Setting
     - Meaning
   * - ``SMARTER_APP_LLMTOOL_EXTENSION_REGISTRY_URL``
     - The url of the registry's signed index. The default is the Smarter Extension registry,
       ``https://smarter-sh.github.io/extensions-registry/index.json``.
   * - ``SMARTER_APP_LLMTOOL_EXTENSION_REGISTRY_PUBLIC_KEY``
     - The registry's Ed25519 public key, base64, which verifies the index's signature. It is
       public, not a secret. While it is empty, the registry is disabled.

An organization can run its own registry, for example of its internal Extensions, by publishing a
signed index in the same format, and setting both values.

Management Commands
-------------------

Each action is also a management command, for scripts and automation:

.. code-block:: console

    python manage.py install_extension --registry weather          # install or update from the registry
    python manage.py install_extension weather-1.0.0.zip --enable  # install an archive, and enable it
    python manage.py uninstall_extension weather
    python manage.py install_official_extensions                   # install the official Extensions

``manage.py initialize_platform`` runs ``install_official_extensions``, which installs the official
Extensions, *calculator*, *date-calculator* and *weather*, from the registry, configures their
secret settings from the platform's Secrets of the same names, for example the weather
Extension's ``google_maps_api_key``, and enables them. An Extension whose required api key the
platform doesn't have is installed, disabled, with a warning. While the registry is disabled, it installs
nothing, and the example LLMClients that list these Extensions are skipped until they are
installed.
