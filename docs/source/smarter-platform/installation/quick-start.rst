:orphan:

Quick Start Guide
===================================

You'll be up and running on your desktop in about 10 minutes! This video follows every step below,
from cloning the smarter-deploy repository to logging in to Smarter.

.. raw:: html

   <iframe width="560" height="315" src="https://www.youtube.com/embed/El8L6zgGyRU" title="Up and running in less than 10 minutes" frameborder="0" allowfullscreen></iframe>

1. Install Docker Desktop.
-------------------------------

Check that your computer meets the :doc:`prerequisites <../prerequisites>`. If you haven't already, download and install `Docker Desktop <https://docs.docker.com/desktop/>`__. This will also install Docker Compose.

.. warning::

   **Installing on a cloud-hosted virtual server?** The steps are the same, but install Docker Engine, the
   ``docker-compose`` command, ``git`` and ``make`` on the server instead of Docker Desktop. Smarter publishes the web
   console on port 9357, over plain HTTP, and the database on port 3306, both with default passwords. Block both ports
   from the internet in the cloud provider's firewall, e.g. the security group on AWS, before you start. Then reach the
   web console through an SSH tunnel from your own computer, at http://localhost:9357:

   .. code-block:: console

      ssh -L 9357:localhost:9357 <user>@<server>

2. Clone the Repository.
-------------------------------

Open your terminal (command prompt) and run the following commands:

.. code-block:: console

   git clone https://github.com/smarter-sh/smarter-deploy.git
   cd smarter-deploy


3. Add Your API Key.
-----------------------------------

Smarter needs an LLM provider's API key to answer prompts. OpenAI is the default provider, and most of the example
resources use it. Create a key at `platform.openai.com <https://platform.openai.com/api-keys>`__, then run the
following commands, with your own key in place of ``sk-...``:

.. code-block:: console

   make                # creates a .env file, with a new encryption key, and the bootstrap-secrets folder
   printf %s 'sk-...' > bootstrap-secrets/openai_api_key

.. important::

   The LLM providers' API keys are not ``.env`` variables, although the video above adds them there. Each one is a
   file in the ``bootstrap-secrets`` folder, named after its :doc:`Smarter Secret <../../smarter-resources/smarter-secret>`,
   such as ``openai_api_key`` or ``anthropic_api_key``. ``.env.example`` lists every name. To add or change a key after
   the next step, write its file, then run this command while the platform is running:

   .. code-block:: console

      docker exec smarter-api python manage.py initialize_platform

Keep the ``.env`` file: its encryption key is what decrypts the API keys that Smarter stores. Its other settings are
optional for running on your desktop, and are documented in the file itself.


4. Initialize the Application.
-------------------------------

This step pulls the Docker containers, stores your API keys as Smarter Secrets, and seeds the platform with test data:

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

Username: admin@example.com (or admin@ your ``SMARTER_PLATFORM_ROOT_DOMAIN``, if you set one in ``.env``)

Password: smarter

.. attention::
   For security reasons, be sure to change the default password after your first login.

7. Download the Smarter Command-Line Interface.
---------------------------------------------------

You'll need to download, install and configure the cli in order to manage AI resources. Get the cli here: `smarter.sh/cli <https://smarter.sh/cli>`__.
