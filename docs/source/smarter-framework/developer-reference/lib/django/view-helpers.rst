View Helpers
====================

The view helpers are the base classes of Smarter's Django views that render HTML. Extend the one that matches the page:

- :doc:`SmarterView <view-helpers/smarter-view>` is the root. It holds the helpers that render a template, strip
  its developer comments and minify the HTML.
- :doc:`SmarterWebHtmlView <view-helpers/smarter-web-html-view>` answers a request with a cleaned-up web
  page: extend it for an ordinary page.
- :doc:`SmarterNeverCachedWebView <view-helpers/smarter-web-never-cached>` is for a public page that must never be cached.

All three serve anonymous visitors. For a page that requires a signed-in user, extend the views of the account app, which
build on these and also resolve the user's account: see :doc:`/smarter-resources/account/views-base`.

.. toctree::
   :maxdepth: 1

   view-helpers/smarter-view
   view-helpers/smarter-web-html-view
   view-helpers/smarter-web-never-cached
