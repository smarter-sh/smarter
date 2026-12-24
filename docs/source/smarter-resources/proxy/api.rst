API Reference
=============

The Proxy passthrough endpoint, ``/api/v1/proxy/<name>/<path>``, and the list of the Proxies
that a caller may use, ``/api/v1/proxy/``. They are enabled when ``SMARTER_APP_PROXY_ENABLE`` is
true, which is the default.

.. automodule:: smarter.apps.backoffice.proxy.api.v1.views
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.api.v1.urls
    :members:
    :undoc-members:
    :show-inheritance:

A Proxy whose custom domain is verified answers at ``https://<name>.<domain>/<path>`` too, whose
urls are these:

.. automodule:: smarter.apps.backoffice.proxy.api.v1.custom_host_urls
    :members:
    :undoc-members:
    :show-inheritance:

The web console's Prompt Passthrough page sends its requests through the session api,
``/api/web/proxy/passthrough/<name>/<path>``, and lists the Proxies it may use with
the Proxy list page's own api, ``/api/web/proxy/listview/``. See `The Prompt Passthrough page`_ below.

.. automodule:: smarter.apps.backoffice.proxy.api.web.passthrough
    :members:
    :undoc-members:
    :show-inheritance:

.. automodule:: smarter.apps.backoffice.proxy.api.web.urls
    :members:
    :undoc-members:
    :show-inheritance:

The Prompt Passthrough page
---------------------------

.. automodule:: smarter.apps.backoffice.proxy.views.passthrough
    :members:
    :undoc-members:
    :show-inheritance:
