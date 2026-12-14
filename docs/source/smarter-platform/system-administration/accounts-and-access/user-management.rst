User Management
===================

**Please review** `Account Management <account-management.html>`_ **before adding users.**

Staff and superusers change users in the web console, on :ref:`The Users page <users-page>`, and add them, one at a time
or a whole class at once: choose **Users** in the Settings section of the sidebar, and then **Add New User**. See
:ref:`The Add New User page <add-users-page>`. The manage.py command, which that page runs for each user, does the same
from a terminal:

.. code-block:: bash

   python manage.py create_user \
     --account_number "####-####-####" \
     --username "newuser" \
     --email "newuser@example.com" \
     --first_name "New" \
     --last_name "User" \
     --password "securepassword" \
     --admin

``--admin`` makes the user staff, who administer each account that they belong to. ``--superuser`` makes them a
superuser, who administers every account. ``--account_admin`` makes them an administrator of this account only, with no
access to the Django admin site. ``--test`` marks them as a test user, as :ref:`The Add New User page <add-users-page>`
explains. Running the command again for the same username updates that user. Add
``--keep_existing`` to never change one: a user who has both the username and the email address is only added to
the account, and the command fails when another user has either.

An email address belongs to one user. The database rejects a second user with the same address,
whatever its case, and sign-up in the web console says that the address already has an account.
Users without an address, e.g. some who sign in with GitHub, are not affected. A platform that was
installed before this rule merges its users who share an address when it upgrades: each address
keeps the user who signed in most recently, and the other users' profiles, resources, api keys and
social sign-ins are moved to it (see :doc:`/smarter-resources/account/user_merge`). The upgrade's
migration logs each merge. To see beforehand what it will merge, run
``python manage.py merge_duplicate_users --dry-run --verbose`` from the new version, against the
database that it will upgrade: it changes nothing.

If you have enabled :doc:`SMTP email <../../../smarter-framework/technologies/smtp>`, a `welcome email <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/templates/account/email/welcome.html>`_
will be sent to the new user with further instructions. Add ``--language`` with another language
of the web console, ``es`` (Spanish), ``fr`` (French) or ``pt-br`` (Brazilian Portuguese), to set the
user's preferred language, which is English by default. The welcome email, and the password email
described below, are written in it. Users who sign up in the
web console get the language of their browser, as the console itself does.
``manage.py send_welcome_email`` re-sends the welcome email, in the user's preferred language unless
you give it another ``--language``.

Two days after the welcome email, the user is sent a second email, which invites them to the Slack
workspace of ``SMARTER_PLATFORM_BRANDING_URL_SLACK`` (by default The Smarter Project's) and introduces its
channels and its AI agent. A Celery Beat task, ``send_slack_invitation_emails``, sends it hourly to every
account contact who is due it, once per email address, when the ``ENABLE_SLACK_INVITATION_EMAIL``
waffle switch is on. The switch is off by default: turn it on in the Django admin to send the email.
Contacts who were welcomed before the platform recorded the welcome email's date are never sent it.
``manage.py send_slack_invitation_email`` sends it now, to a ``--username`` or to any ``--email``,
including someone who isn't a user. Each contact records when it was sent each email
(``AccountContact.welcomed_at`` and ``slack_invited_at``).

Both emails end with an unsubscribe link, and carry ``List-Unsubscribe`` headers, so that mail clients
show their own unsubscribe button. The link opens a page that asks the recipient to confirm, and
records the time in ``AccountContact.unsubscribed_at`` of every contact with the address, in every
account. An unsubscribed address isn't sent either email again, by the platform or by the management
commands. Notices about the account, such as password resets, are still sent.

A new user can be emailed their password, separately from the welcome email, which then tells them to expect it.
Add ``--send_password_email`` to send it, or ``--no-send_password_email`` not to. With neither, it is sent if the
``enable_new_user_password_email`` waffle switch is on, which it isn't by default. The email has the password in plain
text, and is never sent to an existing user.

Without ``--password``, a new user gets a random password. The command doesn't print it, because its
output usually ends up in deployment logs. Add
``--show_password`` to print it, or set another with ``manage.py changepassword <username>``.

.. _users-page:

The Users page
--------------

**Users**, in the Settings section of the web console's sidebar, opens your own user. Change it, and choose **Save**.
To open someone else, type part of their name, username or email address in the box at the top of the page, and choose
one of the suggestions. **Add New User**, beside the box, goes on to the page that adds one.

Who can change whom:

- A superuser finds and changes anyone, and is the only one who can make someone a superuser.
- Staff find the users of the accounts that they belong to. They can change themselves, and ordinary users who are only
  in accounts that the staff user belongs to too. They can see other staff, superusers, and people who are also in
  someone else's account, but not change them: whoever changes an email address or a password can sign in as that user.
- Nobody can change a username, which is how a User manifest finds its user, or their own role, or make themselves
  inactive or a test user.

The fields are those of :ref:`The Add New User page <add-users-page>`, with these differences:

- **Email**: the user's contact in each of their accounts changes with it, so that account notices go to the new address.
- **New password**: leave it empty to keep the one that they have. It isn't emailed to anyone, so tell the user what it
  is. It ends their other sessions.
- **Active**: whether they can sign in. Their resources are kept.
- **Language of the emails**, **Account admin** and **Test user** are the user's in one account. For a user of several,
  choose the account to see and change them there.

.. _add-users-page:

The Add New User page
---------------------

The page, ``/account/users/add/``, is a form that adds one user to the account that you choose: any account for a
superuser, and the accounts that you belong to for staff. It starts with the first of them. To choose another, type part
of its name, or its number, and choose one of the suggestions, which never include an account that you may not add users
to. If there is only one account that you may add users to, it is shown, and there is nothing to choose. The language of the new user's emails starts as your browser's.

To add a whole class, open a CSV file: the form then has a column for each of its users. Cells copied from a spreadsheet
and pasted into the form do the same. A first row may name the columns, in any order:

.. code-block:: text

   email,username,first_name,last_name,password,role,is_account_admin,is_test,send_password_email
   ada@example.edu,alovelace,Ada,Lovelace,,,yes,,
   grace@example.edu,,Grace,Hopper,,staff,,,yes

Without it, the columns are in that order, and the last ones may be left out. Three columns are the email address,
first name and last name.

- **Username**: one that is empty is made from the name, e.g. ``ghopper``.
- **Password**: leave it empty to create a random one. A password that you enter must satisfy the platform's password
  rules. New users can change theirs with Forgot Password on the sign-in page.
- **Email the password**: a new user is emailed their password, entered or random, in plain text, separately from their
  welcome email. It starts as the platform's ``enable_new_user_password_email`` switch is set, and so does an empty
  cell of a CSV file. If it is off, tell them the password that you entered, or have them choose their own with
  Forgot Password.
- **Role**: ``user``, ``staff`` or ``superuser``; an empty or unknown one is ``user``. Staff can add other staff.
  Only a superuser can add a superuser.
- **Account admin**: the user manages every resource in this account, whoever owns it, e.g. as a teaching assistant or
  a department's manager. It gives them no rights in their other accounts, and no access to the Django admin site.
  Staff and superusers always have it.
- **Test user**: only for developers who test the platform itself. A test user is sent no emails, is left out of the
  class progress reports, and is deleted, with everything that they own in this account, whenever the platform's unit
  tests run on this database. Leave it off for real people.

**Check** says what adding each user would do, and saves nothing. **Add** then adds those that can be added, a few
at a time, and shows each one's result. If a user can't be added, it says why: change the form, and check again.

The page never changes an existing user, which :ref:`the Users page <users-page>` does. If a username and email address are both the same user's, e.g. a
student who takes a second course, they join the account, and keep their name, password and role.
Account admin and Test user apply to them in this account only. If only one of
them is, the user is refused, because it is someone else.
