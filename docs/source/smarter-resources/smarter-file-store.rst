Smarter FileStore
=================

Overview
--------

A Smarter **FileStore** is a private folder for the text files that an AI application makes: the notes that it takes, the
forms that it fills in, the reports that it writes. Applying its manifest creates the folder, with a size limit and a date on
which its files are deleted. You need no cloud account of your own.

.. image:: /_static/resources/file-store.svg
   :alt: The person: Please write up today's visit. The assistant: Rex: sprained paw, a week's rest. The person: Yes,
         save it. The assistant: Saved. The app's private folder now has a new file, visit-2026-12-22.md. Private:
         You need no cloud account of your own. A size limit: Smarter warns you at 80% full. Separate tools: To find
         files, to save and to delete them. An end date: You choose when the files are deleted.
   :width: 100%
   :class: img-bottom-margin

Files that you already keep somewhere stay there: a :doc:`FileLibraryPlugin <llmtool/plugin/file-library>` can read
them from your own bucket or cloud drive. Records with fields, such as appointments and orders, go in a
:doc:`Database <smarter-database>`.

How It Works
------------

A FileStore is managed with the ``smarter`` CLI:

.. code-block:: console

    smarter apply -f file-store.yaml
    smarter describe filestore clinic_documents
    smarter get filestores
    smarter delete filestore clinic_documents

An LLMClient uses it through FileLibraryPlugins, each of which finds, saves or deletes files. See *An app's own files* in
:doc:`llmtool/plugin/file-library`.

``delete`` deletes the FileStore and its files, of which Smarter keeps a final copy for 30 days. It refuses while a
FileLibraryPlugin still uses the FileStore.

The Manifest
------------

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: FileStore
    metadata:
      name: clinic_documents
      description: The visit summaries that the clinic's assistant writes.
      version: 1.0.0
    spec:
      config:
        limitMb: 500
        lifecycle:
          deleteAfterDaysUnused: 180

``limitMb`` is how many megabytes the files may take up. A file that doesn't fit is refused when the app saves it, and
Smarter emails you when the FileStore is 80% full. ``lifecycle`` is required, and works as it does for a
:doc:`Database <smarter-database>`: the files are deleted after a time without use, on a date, or never, and you are told
30 days and 7 days before.

``status`` is read only. It reports how full the FileStore is, when it was last used, and when its files will be deleted.

Technical Reference
-------------------

A FileStore and a Database share the ``storage`` app, whose reference pages are listed under
:doc:`Database <smarter-database>`. :doc:`ADR-054 </adr/054-app-storage>` explains the design.
