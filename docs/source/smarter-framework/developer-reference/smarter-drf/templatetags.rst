Template Tags
==============

The drf app adds one Django template filter, ``unescape_unicode``. It decodes backslash escapes, such as the one that stands
for an accented letter, and removes the quotes and backslashes that Python's notation for bytes leaves in a string.

.. toctree::
   :maxdepth: 1

   templatetags/custom-filters
