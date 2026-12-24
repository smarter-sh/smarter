"""
The files that a person attaches to a chat message, for the LLM to read: images, documents, recordings and text files.

- :mod:`~smarter.apps.backoffice.llmtool.attachments.service`: take an upload, report whether it is ready, and build the
  message that it is sent with.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.prepare`: what the worker does with an upload: it finds out what the
  file is, shrinks an image, and extracts a document's text.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.images`: images, and the page images of a scanned PDF.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.text`: files of text, e.g. a CSV file, JSON or Python code.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.sql`: a long SQL dump, shortened to its definitions and sample rows.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.pdf`: the text of a PDF.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.office`: the text of Microsoft Office and OpenDocument files.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.mail`: the text of an email that was saved as a file.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.audio`: which kind of recording a file is.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.view`: which images each request to the LLM shows, and their data.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.toolkit`: the tool with which the LLM opens an earlier attachment, which
  :mod:`~smarter.apps.backoffice.llmtool.attachments.toolkit_loader` gives to a prompt.

**The steps.** The chat uploads a file as soon as the person picks, pastes or drops it. The request saves the file
privately in the platform's storage, and queues a task. The worker prepares the file and inserts its
:class:`~smarter.apps.backoffice.prompt.models.PromptMedia` row, for which the chat waits before it lets the person send.
The prompt then names the files, and its message holds the text of each document, and a link to each image. A link
becomes the image's data only in the request to the LLM, so the conversation's thread and the journal stay small.

An LLMClient's ``spec.config.media.attachments`` turns them on. A file's name and contents are the person's, so nothing
here logs them.
"""
