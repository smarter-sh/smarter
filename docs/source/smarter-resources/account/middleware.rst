CSRF Middleware
===============

The CSRF middleware adds a request's own origin to ``CSRF_TRUSTED_ORIGINS`` when the request is for a
deployed LLMClient or its configuration. :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`
decides that, so the middleware belongs to the account app. The framework's other middleware is
described in :doc:`/smarter-framework/developer-reference/lib/django/middleware`.

.. autoclass:: smarter.apps.core.account.middleware.csrf.SmarterCsrfViewMiddleware
    :members:
    :show-inheritance:
    :exclude-members: __init__
