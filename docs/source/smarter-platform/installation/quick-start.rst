:orphan:

Quick Start Guide
===================================

You'll be up and running on your desktop in about 10 minutes! This video follows every step below,
from cloning the smarter-deploy repository and configuring its .env file to logging in to Smarter.

To try Smarter without installing it, or to share it with a team, see the
:ref:`hosting options <smarter-hosting-options>`: a Smarter hosting partner can give you an account on an
installation that it already runs.

.. raw:: html

   <iframe width="560" height="315" src="https://www.youtube.com/embed/El8L6zgGyRU" title="Up and running in less than 10 minutes" frameborder="0" allowfullscreen></iframe>

1. Install Docker Desktop.
-------------------------------

Check that your computer meets the :doc:`prerequisites <../prerequisites>`. If you haven't already, download and install `Docker Desktop <https://docs.docker.com/desktop/>`__. This will also install Docker Compose.

2. Clone the Repository.
-------------------------------

Open your terminal (command prompt) and run the following commands:

.. code-block:: console

   git clone https://github.com/smarter-sh/smarter-deploy.git
   cd smarter-deploy


3. Prepare Your Environment File.
-----------------------------------

Smarter requires a .env file with your credentials and configuration. You can scaffold a template using the following command:

.. code-block:: console

   make                # creates a .env file in the root of the repo

.. important::

   Open the newly created .env file and add your credentials (API keys, passwords, etc.) as needed. The application will not run without this step.
   Note that `.env` contains copious inline documentation that you can refer to for specific configuration and technical guidance.

.. raw:: html

   <img src="https://cdn.smarter.sh/images/dot-env.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Smarter Login Screen"/>


4. Initialize the Application.
-------------------------------

This step pulls the Docker containers, and seeds the platform with test data:

.. code-block:: console

  make init


5. Start the Application.
-------------------------------

Run the following command to start all Docker containers and launch the web server:

.. code-block:: console

  make run

The web console will be available at: http://127.0.0.1:9357/ or http://localhost:9357
If you see a login screen, your deployment is working!

.. raw:: html

   <img src="https://cdn.smarter.sh/images/smarter-login-screen.png"
        style="width: 100%; height: auto; display: block; margin: 0 0 1.5em 0; border-radius: 0;"
        alt="Smarter Login Screen"/>



6. Log In.
-------------------------------

Go to http://localhost:9357/login/ and log in with:

Username: admin@smarter.sh
Password: smarter

.. attention::
   For security reasons, be sure to change the default password after your first login.

7. Download the Smarter Command-Line Interface.
---------------------------------------------------

You'll need to download, install and configure the cli in order to manage AI resources. Get the cli here: `smarter.sh/cli <https://smarter.sh/cli>`__.

Running It on a Server
----------------------

The same steps run Smarter on one Linux virtual server, e.g. on AWS EC2, for a trial or a pilot. Install Docker and
Docker Compose there instead of Docker Desktop.

.. warning::

   This installation is made for one computer. It serves plain HTTP, and it publishes the web console's port, 9357, and
   the database's, 3306, with default passwords. Don't open either port to the internet. Close both in the server's
   firewall (on AWS, its security group), and reach the web console through an SSH tunnel, then open
   http://localhost:9357 on your own computer:

   .. code-block:: console

      ssh -L 9357:localhost:9357 <user>@<server>

It doesn't scale automatically, it has no scheduled backup, and there is no spare if the server fails. For
production, use :doc:`Kubernetes <production-deployment>` or a `Smarter hosting partner <https://smarter.sh/partners>`__.

Next Steps
----------

- **Put an application that you already have behind Smarter.** The Proxy is already on. See
  :ref:`Deploying the Proxy on its own <smarter-proxy-deploying>`, and
  `Getting Started With Smarter Proxy Service <https://blog.smarter.sh/2026/12/09/getting-started-smarter-proxy/>`__.
- **Build a new one.** Follow the tutorial `Your First AI Application
  <https://blog.smarter.sh/2026/11/23/first-ai-application-part-1-workbench/>`__.
- **Plan for production.** Compare the :ref:`hosting options <smarter-hosting-options>`.
