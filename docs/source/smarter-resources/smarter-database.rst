Smarter Database
================

Overview
--------

A Smarter **Database** gives an AI application a place to remember things: the appointments that a clinic's assistant
books, the orders that a shop's assistant takes. Applying its manifest creates a MariaDB database for that one app, with
its own logins, a size limit, nightly backups and a date on which its data is deleted. It needs no database administrator.

.. image:: /_static/resources/database.svg
   :alt: The person: Is Friday at 10 free? The assistant: It is. What is your name? The person: Maria Lopez The
         assistant: You're booked, Maria. The app's table of appointments now has a row for Friday at 10:00, Maria
         Lopez. Its own database: Shared with no other application. A size limit: Smarter warns you at 80% full.
         Nightly backups: Smarter makes them by itself. An end date: You choose when the data is deleted.
   :width: 100%
   :class: img-bottom-margin

Data that you already keep somewhere stays there. A :doc:`SqlConnection <smarter-connection>` reaches an existing
database, and a Database is for data that has no other home. An app's text files go in a :doc:`FileStore
<smarter-file-store>`.

How It Works
------------

A Database is managed with the ``smarter`` CLI:

.. code-block:: console

    smarter apply -f database.yaml
    smarter describe database clinic_appointments
    smarter get databases
    smarter delete database clinic_appointments

- ``apply`` creates the database in the background. ``describe`` reports ``ready`` in ``status.state`` once it can be used.
- Smarter also creates a SqlConnection with the Database's name. The app's :doc:`SqlPlugins <llmtool/plugin/sql>` name it
  to read the data and to change it.
- ``delete`` deletes the Database and its data, and keeps a final backup for 30 days. Smarter refuses while a SqlPlugin
  still uses the database.

The Manifest
------------

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: Database
    metadata:
      name: clinic_appointments
      description: The appointments that the clinic's assistant books.
      version: 1.0.0
    spec:
      config:
        limitMb: 500
        lifecycle:
          deleteAfterDaysUnused: 180

- ``limitMb`` is how many megabytes the database may hold. Leave it out for the platform's default. The operator sets the
  default and the largest limit that a manifest may ask for (:doc:`/smarter-platform/configuration`).
- ``lifecycle`` says when the data is deleted, and is required. See `Lifecycle`_.

``status`` is read only. It reports the server, the database's name, your username, the name of the Secret with your
password, the SqlConnection, how full the database is, when its data will be deleted, and the scripts that have run.

The Name on the Server
----------------------

Smarter chooses the database's name on the MariaDB server, such as ``app_123456789012_42_clinic_7``, so that an
administrator who reads the server's list of databases can tell whose each one is. After ``app_`` come the number of the
owner's account, without its hyphens, the owner's user id, the Database's own name, cut short if it is long, and its id. The
id makes the name unique, so two people may both have a Database named ``clinic``. The name never changes, and the Django
admin's list of Databases shows it and can search for it.

Two Logins
----------

Each database has two logins, because its owner and its app need different things:

- **Yours** may do anything in this one database. Use it with any MariaDB client, such as MySQL Workbench or DBeaver, from
  a network that reaches the server.
- **The app's** may read, add, change and delete rows. It can't create, alter or drop a table, so an LLM that is tricked
  into misbehaving can't destroy the database's structure.

Both passwords are :doc:`Secrets <smarter-secret>` of yours. No LLM ever sees either of them.

Changing the Tables
-------------------

:doc:`App Builder </adr/052-app-builder>` creates and changes the tables with numbered SQL scripts. It explains what a script
does, and shows it to you. Nothing runs until you approve it. Smarter then backs the database up, runs the script as your
login, and records the result. A script that has run is never edited, so the scripts, in order, are the complete history
of the database's structure. The next change is a new script.

You can also change the tables yourself, with your own login. App Builder's scripts don't record what you do that way.

Rules That Always Hold
----------------------

Some rules must hold however many people use the app at the same moment, e.g. that two appointments never overlap. Put such a
rule in the table, where MariaDB keeps it, and refuses any change that would break it. This needs no code and no
:doc:`Extension </smarter-platform/system-administration/llm-providers-and-extensions/extensions>`.

A clinic whose appointments last 30 minutes, and start on the hour or the half hour, needs two constraints:

.. code-block:: sql

    CREATE TABLE appointments (
      id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
      patient_name VARCHAR(200) NOT NULL,
      patient_phone VARCHAR(40) NOT NULL,
      starts_at DATETIME NULL,
      cancelled_from DATETIME NULL,
      CONSTRAINT one_patient_at_a_time UNIQUE (starts_at),
      CONSTRAINT on_the_half_hour CHECK (MINUTE(starts_at) IN (0, 30) AND SECOND(starts_at) = 0)
    );

- Every appointment fills one fixed slot, so two of them overlap only if they start at the same time. ``UNIQUE`` refuses the second
  one, even when two receptionists book it at the same instant, and the assistant offers another time. With several
  doctors, use ``UNIQUE (doctor_id, starts_at)``.
- A cancelled appointment must free its slot. ``UPDATE appointments SET cancelled_from = starts_at, starts_at = NULL WHERE id = ...``
  does it in one statement, because a ``UNIQUE`` key allows any number of empty values.
- ``NOT NULL`` and ``FOREIGN KEY`` keep other rules in the same way.

Appointments of different lengths can overlap without starting together, which no key prevents. Offer fixed slots, and let
a longer visit take several of them, one row each.

Limits
------

Smarter measures each database every hour. It emails you when the database is 80% full. At 100% both logins lose the right to add
data, and you are told. The data can still be read and deleted, and the database opens again once there is room, or
once you apply a larger ``limitMb``.

Lifecycle
---------

Data that nobody decided to keep still has to be paid for and protected, so every manifest makes exactly one of these choices:

==============================  =====================================================================================
``lifecycle``                   When the data is deleted
==============================  =====================================================================================
``deleteAfterDaysUnused: 180``  After this many days without use, at least 60. Each use starts the count again.
``deleteOn: 2027-06-30``        On this date, e.g. when a course ends
``keepForever: true``           Never
==============================  =====================================================================================

Smarter emails you 30 days and 7 days before a deletion. With ``deleteAfterDaysUnused``, using the database cancels it.
A final backup is kept for 30 days afterwards. The Database resource itself remains, and applying its manifest again starts a new, empty database.

Backups
-------

Every database is backed up each night, and before each script. Smarter keeps those backups for 30 days.

To take a complete SQL dump of a database with you, use **Deboard** on its app's page in
:doc:`App Builder </smarter-framework/smarter-app-builder>`.

Technical Reference
-------------------

:doc:`ADR-054 </adr/054-app-storage>` explains the design, and what was rejected.

.. toctree::
   :maxdepth: 1

   storage/manifest
   storage/models
   storage/brokers
   storage/services
   storage/tasks
   storage/management-commands
