Views
========

These views serve the web console's API key pages. The **list view** is the page ``/authtoken/``, and the **detail view** is
one key's manifest page, ``/authtoken/<key id>/``. Both are drawn by the React console. The **api** gives the list its data
as JSON, and carries out its clone, rename and delete actions. A key appears in urls by its public ``key_id``, never by the
key or its digest.

.. toctree::
   :maxdepth: 1

   views/api
   views/detailview
   views/listview
