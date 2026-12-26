Manifest
=========

``SmarterAuthToken`` is the kind of :doc:`manifest </smarter-framework/smarter-manifests>` that creates a Smarter API key.
Its Pydantic **model** defines and validates the manifest's fields. Its **broker** applies, describes, lists and deletes API
keys when the cli api asks. Only the key's digest is stored, so save the key when it is created, because it can't be
displayed again.

.. toctree::
   :maxdepth: 1

   manifest/broker
   manifest/model
