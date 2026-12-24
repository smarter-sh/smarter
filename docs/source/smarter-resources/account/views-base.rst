Signed-in Views
===============

These are the base classes of the views that know who is asking: the web console's signed-in pages,
and the apis that a deployed LLMClient serves. Each mixes in
:class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, which resolves the request's user,
user profile and account, and builds on the framework's
:class:`~smarter.lib.django.views.SmarterWebHtmlView` or :class:`~smarter.lib.django.views.SmarterView`
(see :doc:`/smarter-framework/developer-reference/lib/django/view-helpers`).

.. autoclass:: smarter.apps.core.account.views.base.SmarterAuthenticatedWebView
   :members:
   :undoc-members:
   :inherited-members:
   :show-inheritance:

.. autoclass:: smarter.apps.core.account.views.base.SmarterAuthenticatedCachedWebView
   :members:
   :undoc-members:
   :show-inheritance:

.. autoclass:: smarter.apps.core.account.views.base.SmarterAuthenticatedNeverCachedWebView
   :members:
   :undoc-members:
   :show-inheritance:

.. autoclass:: smarter.apps.core.account.views.base.SmarterAdminWebView
   :members:
   :undoc-members:
   :show-inheritance:

.. autoclass:: smarter.apps.core.account.views.base.SmarterOptionallyAuthenticatedApiView
   :members:
   :undoc-members:
   :show-inheritance:
