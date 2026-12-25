Account Management
==================

Unlike traditional Django applications, Smarter adds an Account model that reside **above**
the User model. Each Account can have multiple Users associated with it. Hence, with Smarter,
the true *unique combination* for authentication is the pair of (Account, User), rather than just User alone.
This relationship is implemented as a UserProfile model that links Users to Accounts.

Smarter Accounts are typically used for group / team management, internal billing, and permissioning.
For the avoidance of doubt, this means that cost accounting is done at the Account level, not the User level.
Though in many cases, audit and forensics may be done at the User level using custom Sql queries.

.. _account-permissions:

How accounts work, for staff users
----------------------------------

Accounts form a tree, like an organization chart: a company, its departments, and their teams. If you are a new staff
user, start with this picture. The first half shows which accounts you can change, and the second whose resources each
account can use:

.. figure:: /_static/account-permissions.svg
   :alt: Two trees of the same accounts: Smarter, Stackademy Corp and Pixel Forge Studios under it, IT, Accounting and
         HR under Stackademy Corp, and HR Recruiting under HR. A staff user who belongs to Stackademy Corp and IT can
         read Stackademy Corp, change IT, change only the sharing switch of Accounting, HR and HR Recruiting, and
         can't open the others. IT shares with the whole company, but HR's sharing switch is off, so neither HR nor
         HR Recruiting can use what IT shares. Every account can use what Smarter shares.
   :width: 100%

   What a staff user controls, and what is shared.

In words:

- **Your own account is read-only.** Staff of an account above it, or a superuser, change it.
- **You can change an account that you belong to when you also belong to one above it.** Only a superuser can change
  its parent, and whether it is active.
- **In every other account under yours, you can change one thing**: whether it can use resources that other accounts
  share. You can read the rest of its record, but not its resources.
- **The Smarter account is different.** Every account is under it, so belonging to it gives its staff no say in the
  others, and no account can refuse what it shares, because it owns the platform's Providers.

Other users, an account's administrators included, can't open the Account page.

Creating Accounts
-----------------

Staff and superusers create accounts in the web console, one at a time or several at once: choose **Account** in the
Settings section of the sidebar, and then **Add New Account**. See :ref:`The Add New Account page <add-accounts-page>`.
The manage.py command, which the page runs for each account, does the same from a terminal:

.. code-block:: bash

   python manage.py create_account --company_name "My Organization" --account_number "####-####-####"

Without ``--account_number``, a new account gets a random number. With the number of an existing account, the command
changes that account's company name. Add ``--create_only`` to never change an existing account: the command then fails
when one has the company name or the account number.

The command also has an option for each other field, e.g. ``--country CA --timezone America/Vancouver``, as
``manage.py create_account --help`` lists them. Two options place the account in its organization:

.. code-block:: bash

   python manage.py create_account --company_name "My Organization: IT" \
     --parent "####-####-####" \
     --share_scope "####-####-####"

``--parent`` is the number of the account above it. ``--share_scope`` is ``self``, or the number of one of the accounts
above it. :ref:`The table below <add-accounts-page>` explains both. ``--no_shared_resources`` keeps the account, and
those under it, from using what other accounts share. ``--has_students`` marks the account as a course's: see
:ref:`Students <students>`.

.. note::

  Users can't use another account's resources, unless that account shares them.

.. _account-page:

The Account page
----------------

**Account**, in the Settings section of the web console's sidebar, opens your own account: the one that the console
acts as. For staff, it is read-only.

To open another account, type part of its name, or its number, in the box at the top of the page, and choose one of the
suggestions. A superuser can open every account, and staff the ones that they belong to and those under them. With only
one, the box is disabled. **Add New Account**, beside the box, goes on to the page that creates one.

Change the account's fields, which are those of :ref:`the table below <add-accounts-page>`, and choose **Save**. Only
the fields that you changed are checked and saved. The page disables those that you can't change, as
:ref:`the picture above <account-permissions>` explains. If you can't open the account's parent, the page doesn't name
it. Nobody can change the account number, or the Smarter account's place at the top of the tree.

Under **Organization and sharing**, a diagram shows what the settings do. On the left is whose resources the account can
use, and on the right, who can use its own. Green accounts share, red ones are blocked by a sharing switch that is off,
and nothing is shared with the gray ones. The diagram follows the form as you change it, so you see the result before
you save. It names only the accounts that you can open, at most five of each kind, and says when there are others.

**Can use resources shared by other accounts** is on unless someone turns it off. Turning it off affects the account
and every account under it. They can still use their own resources, what they share with one another, and the Smarter
account's. Before you save, the page lists the shared resources that they use now, and says what happens to each:

- An Orchestrator's shared LLM Clients, and a Provider that an LLM Client names, **stop working at once**.
- Other shared resources that are already attached, such as a guardrail, a plugin or a connection, **keep working**.
  Nobody in these accounts can attach them to anything else.

A shared Proxy that people call by name isn't in the list, because Smarter doesn't keep a record of who calls it. These
accounts can't call it any more.

The setting decides what an account can use. It isn't a privacy wall: a person who also belongs to the account that
shares, or a superuser, still sees its resources.

An account can't move under itself, or under an account that is under it. If an account under it shares its resources
with one that would no longer be above it, change that sharing first.

.. _add-accounts-page:

The Add New Account page
------------------------

The page, ``/account/add/``, is a form that creates one account, e.g. for a class or a department. To create several,
open a CSV file: the form then has a column for each of its accounts. Cells copied from a spreadsheet and pasted into
the form do the same. The first row names the columns, in any order. ``company_name`` is required, and so is
``parent`` unless you are a superuser:

.. code-block:: text

   company_name,account_number,parent,share_scope,country,timezone
   "Physics 101, Fall",,1234-5678-9012,,CA,America/Vancouver
   Physics IT,,1234-5678-9012,1234-5678-9012,CA,America/Vancouver

For a single account, the form has the same sharing diagram as :ref:`the Account page <account-page>`.

The page's template has every column. They are named as in this table:

.. list-table::
   :header-rows: 1
   :widths: 24 76

   * - Field
     - What it does
   * - ``company_name``
     - The account's name. It must be different from every other account's, in any case.
   * - ``account_number``
     - Identifies the account, e.g. ``1234-5678-9012``, and can't be changed later. An empty one gets a random number.
   * - ``is_active``
     - ``no`` creates the account inactive: the Providers that it owns then answer no prompts. Its users can still
       sign in.
   * - ``parent``
     - The number of the account above this one, e.g. the company that a department belongs to. The account's users can
       use whatever the accounts above it share with the accounts under them, but a parent can't see the resources of
       the accounts under it. The form suggests accounts as you type part of a name or number. Staff must choose an
       account that they belong to, and are shown no others. Only a superuser may leave it empty, which creates a
       top-level account, because the owner of a top-level account is billed for its usage.
   * - ``share_scope``
     - Who else may use, but not change, everything that the account owns. Empty is nobody. ``self`` is the accounts
       under this one. The number of its parent, or of an account above that, is every account under that one, which is
       how an IT department shares with its whole company. Only a superuser may share with every account on the
       platform, with the Smarter account's number.
   * - ``use_shared_resources``
     - ``no`` keeps the account, and every account under it, from using what other accounts share. The Smarter account's
       resources, and those that these accounts share with one another, aren't affected. Empty is ``yes``. After you
       create the account, only staff of an account above it, or a superuser, can change this.
   * - ``country``, ``language``, ``timezone``, ``currency``
     - For your records: an `ISO 3166 <https://www.iso.org/iso-3166-country-codes.html>`__ country code, a
       `BCP 47 <https://www.rfc-editor.org/info/bcp47>`__ language tag, an `IANA <https://www.iana.org/time-zones>`__
       time zone and an `ISO 4217 <https://www.iso.org/iso-4217-currency-codes.html>`__ currency code.
       The form starts with your browser's country and its currency, and with the time zone of Smarter's servers,
       usually ``UTC``. The form offers the console's languages; a file may
       have any language tag.
       They appear in the account's reports and manifest. They don't change the language of the console or of emails,
       the times in reports, or the currency that costs are in. A user's own language is chosen when they are added.
   * - ``phone_number``, ``address1``, ``address2``, ``city``, ``state``, ``postal_code``
     - The account's contact details, all optional. For ``state``, the form suggests the regions of the chosen country,
       from ISO 3166-2, by their names or codes, e.g. ``BC`` for British Columbia. Any other text is accepted too.

See :doc:`Account </smarter-resources/account/resources/account>` for how accounts form an organization.

**Check** says whether each account can be created, and saves nothing. **Create** then creates those that can be, and
shows each one's account number, with a link to the :ref:`Add New User page <add-users-page>` for that account. The page
never changes an existing account, which :ref:`the Account page <account-page>` does: one whose company name or account number is taken is refused, and says why.

A parent must exist before the accounts under it. A superuser creates the company first. Then they, or the company's
staff, create its departments with the company as their parent.

A staff user becomes an administrator of each account that they create, because staff may only add users to accounts
that they belong to. The web console stays on the account that they were using until they sign out. After that, it
starts on the newest account that they belong to, and they can switch to another. A superuser, who administers every
account, isn't added to the ones that they create.
