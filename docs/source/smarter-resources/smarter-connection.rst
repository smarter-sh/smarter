Smarter Connection
===================

Overview
--------

A Connection is a Smarter resource type that defines and stores the credentials
and configuration needed to access an external system on which an AI application
depends — most commonly a relational database or a REST API.

.. image:: /_static/resources/connection.svg
   :alt: On the left: Sales assistant, through a SqlPlugin; Support assistant, through a SqlPlugin; Order tracker,
         through an ApiPlugin. In the middle, Connection: Where the system is; How to sign in; How long to wait; A
         Secret for its password. On the right: Your database, with a SqlConnection; Your REST API, with an
         ApiConnection. When the system moves or its password changes, you change it here, for every application.
   :width: 100%
   :class: img-bottom-margin

Like every Smarter resource, a Connection is declared through a manifest
conforming to the Smarter Application Manifest (SAM) specification, with
apiVersion, kind, metadata, and spec sections. The spec captures the connection
details required to establish a session with the target system: engine/driver,
network location, authentication credentials, and pooling or timeout behavior,
depending on the connection type. Once applied, a Connection exists as a named,
reusable resource that other resources in the platform — such as Plugins or
data-driven applications — can reference by name to read from or write to that
backend, without needing to redeclare connection details in every dependent
resource.

Connections exist to separate how to reach a system from what to do with it once
connected. This separation keeps credentials centralized and governed in one place,
allows a single underlying system to be shared across multiple applications or
environments through a simple name reference, and lets connection details change
independently of the resources that depend on them. Because a Connection is a
first-class SAM resource, it follows the same lifecycle as every other resource
type in the platform — apply, get, describe, delete — so database and service
connectivity can be managed declaratively, version-controlled, and audited
alongside the rest of an AI application's configuration, rather than handled
as out-of-band infrastructure setup.

**Connection Types**

 - :doc:`connection/resources/api`: Connect to REST APIs.
 - :doc:`connection/resources/sql`: Connect to SQL databases.


.. seealso::

    - :doc:`Smarter API Manifest (SAM) <../smarter-framework/smarter-api>`
    - :doc:`Smarter LLMClient <../smarter-resources/smarter-llmclient>`
    - :doc:`Smarter CLI <../smarter-framework/smarter-cli>`
    - :doc:`Smarter Chat <../smarter-framework/smarter-chat>`


Example Manifest
-----------------------

.. code-block:: yaml
   :caption: Example SQL Database Connection Manifest

   apiVersion: smarter.sh/v1
   kind: SqlConnection
   metadata:
     description: Read-only connection to Stackademy's course catalogue, the courses table of the stackademy database at smarter-mariadb:3306
     name: stackademy_catalog_db
     tags:
       - stackademy
       - sql
     annotations:
       smarter.sh/stackademy/owner: Stackademy IT
       smarter.sh/stackademy/purpose: the course catalogue, for the Stackademy SQL advisor
     version: 1.0.0
   spec:
     connection:
       authenticationMethod: tcpip
       database: stackademy
       dbEngine: django.db.backends.mysql
       username: stackademy_catalog
       hostname: smarter-mariadb
       maxOverflow: 10
       password: stackademy_catalog_db_password # the name of a Secret, not the password itself
       poolSize: 5
       port: 3306
       timeout: 30
       useSsl: false

From `src/frontoffice/connections/sql/stackademy-catalog-db.yaml <https://github.com/smarter-sh/stackademy/blob/main/src/frontoffice/connections/sql/stackademy-catalog-db.yaml>`__ in the :doc:`Stackademy example project </smarter-framework/smarter-manifests/stackademy>`.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   connection/api
   connection/const
   connection/execution
   connection/manifest
   connection/models
   connection/receivers
   connection/resources
   connection/serializers
   connection/signals
   connection/ssh
   connection/tasks
   connection/urls
   connection/views
