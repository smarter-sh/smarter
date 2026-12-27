"""
Django's management package of the secret app, in which ``manage.py`` finds the app's commands.

The commands are in :mod:`~smarter.apps.core.secret.management.commands`. An operator uses them to print or replace a
credential on the server, and every deployment uses one to create the platform's first credentials.
"""
