"""
Chat attachments: the images, documents, recordings and text files that users attach to a message for the LLM to read.

- :mod:`~smarter.apps.backoffice.llmtool.attachments.service`: accepts uploads, reports their status, and builds the
  message that includes them.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.prepare`: the worker's entry point, which detects a file's type and
  dispatches it to the modules below.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.images`: resizes and re-encodes images, including the page images
  of a scanned PDF.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.text`: decodes text files, such as CSV, JSON and Python source
  code.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.sql`: condenses a long SQL dump to its definitions and sample rows.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.pdf`: extracts the text of a PDF.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.office`: extracts the text of Microsoft Office and OpenDocument
  files.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.mail`: extracts the text of an email saved as a file.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.audio`: detects the format of a recording.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.view`: selects the images that each LLM request includes, and
  embeds their data.
- :mod:`~smarter.apps.backoffice.llmtool.attachments.toolkit`: the tool with which the LLM reopens an earlier
  attachment. :mod:`~smarter.apps.backoffice.llmtool.attachments.toolkit_loader` adds it to a prompt.

**Processing.** The chat uploads a file as soon as the user picks, pastes or drops it. The request saves the file to the
platform's private storage and queues a Celery task. The worker prepares the file and inserts its
:class:`~smarter.apps.backoffice.prompt.models.PromptMedia` row; the chat does not allow the message to be sent until
that row exists. The prompt then references the files by token, and its message contains the text of each document and a
link to each image. Links are replaced with image data only in the request to the LLM, which keeps the conversation's
thread and the journal small.

Attachments are enabled by the LLMClient's ``spec.config.media.attachments``. File names and contents are the user's
private data, and are therefore never logged by this package.
"""
