View Helpers
====================

The Smarter View Helpers are a collection of Django view classes that provide
common functionality for web views in the Smarter application: HTML sanitizing,
minimization, rendering and caching. The views that sign the user in and resolve
their account build on them, in the account app (see
:doc:`/smarter-resources/account/views-base`).

.. important::

   These view helpers are designed to be used as base classes for your own
   Django views. By inheriting from these helpers, you can more confidently
   implement common web view functionality without having to reinvent the wheel.


.. toctree::
   :maxdepth: 1

   view-helpers/smarter-view
   view-helpers/smarter-web-html-view
   view-helpers/smarter-web-never-cached
