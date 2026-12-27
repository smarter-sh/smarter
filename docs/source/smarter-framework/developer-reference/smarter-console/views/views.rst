Console Pages
=============

The backend of the console's own pages has three parts:

- :doc:`Authentication <authentication>`: signing in on a multitenant platform, the audit log of failed sign-ins, the
  profile image, and the Download My Data export.
- :doc:`Logs <logs>`: the live stream of the server's log, and the terminal, a shell in the server's container for
  superusers.
- :doc:`Console page urls <views/urls>`: the url of the dashboard page, ``/dashboard/``.

.. toctree::
   :maxdepth: 1

   authentication
   logs
   views/urls
