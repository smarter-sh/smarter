# pylint: disable=W0707,W0718
"""
A placeholder for the REST API views, not yet written, with which a program would manage Smarter API keys.

An API key identifies a program to Smarter, in place of a username and password. Organizations replace their keys
regularly, and might want to automate that with this API. For now, users manage their keys in the web console
(:mod:`smarter.apps.core.drf.api.web.keys`), or with a manifest of the kind ``SmarterAuthToken``.

The module defines nothing, and no URL leads here, because :mod:`smarter.apps.core.account.api.v1.urls` doesn't import
it. Importing it only prints a reminder that the views remain to be written.
"""

print("to do: implement api key views for smarter api.")
