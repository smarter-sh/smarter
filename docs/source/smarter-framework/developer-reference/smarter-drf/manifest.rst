Manifest
=========

``AuthToken`` is the kind of :doc:`manifest </smarter-framework/smarter-manifests>` that creates a Smarter API key.
Its Pydantic **model** defines and validates the manifest's fields. Its **broker** applies, describes, lists and deletes API
keys when the cli api asks. Only the key's digest is stored, so save the key when it is created, because it can't be
displayed again.

``SmarterAuthToken`` is the kind's former name. It was deprecated on 2027-01-01, and is planned to be removed on 2028-01-01. Its
broker and model are thin subclasses of ``AuthToken``'s.

.. toctree::
   :maxdepth: 1

   manifest/broker
   manifest/model
