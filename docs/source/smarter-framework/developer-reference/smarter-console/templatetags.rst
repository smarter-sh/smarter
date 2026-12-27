Dashboard Templatetags
=======================

The console app adds one Django template filter, ``to_locale``. It turns a language code into a locale name, e.g. ``en-us``
into ``en_US``, which the page's Open Graph ``og:locale`` tag requires. The console's own text is translated in its React
app: see :doc:`/smarter-framework/developer-reference/translations`.

.. toctree::
   :maxdepth: 1

   templatetags/smarter_i18n
