ADR-053: A Worker Prepares an Attached File, and the Thread Holds a Link to It
==============================================================================

Status
------
Accepted.

Context
-------
People explain their work with what they already have: a screenshot, a price list, a contract, a database script. An LLM
reads pictures and text only, and each kind of file needs its own way of becoming one or the other. Opening a large or a
hostile file takes seconds and memory that a web request can't spare. An LLM keeps nothing between requests, so a picture
is sent, and paid for, again with each one. And the files are a person's own, which must not end up in public storage or
in a log.

Decision
--------
1. **A file is uploaded when it is chosen, not when the message is sent.** The request checks its size, saves it
   privately in the platform's storage under a random token, and queues a task. The chat waits until each file is ready before
   it lets the person send, so a prompt never waits for a file.
2. **A worker prepares it.** It finds out what the file is from its contents, not from its name. It turns a picture into
   a PNG or a JPEG of at most 2,000 pixels a side, and deletes the original. It extracts a document's text, writes down
   what a recording says, and makes pictures of a scanned PDF's pages. A failure is told to the person in plain words.
3. **The LLM gets the picture itself, or the document's text.** The text is part of the message, so the guardrails, the
   compaction and the journal treat it as they do what the person writes.
4. **The thread holds a link to a picture, never its bytes.** The link becomes data only in the request to the LLM. The
   prepared pictures are cached in Redis for an hour, so a conversation reads each one from storage once.
5. **The LLM sees the pictures of the person's last three messages.** An older one becomes a note with its number, and
   a tool, ``smarter_attachment_open``, shows it again, or reads the next part of a long document.
6. **The manifest turns it on**, with ``spec.config.media.attachments``, and caps the files of a conversation. An
   LLMClient whose model can't read pictures says so to the person.
7. **The files leave with their conversation**, as :doc:`ADR-049 <049-media>` has it for the files that the LLM makes.

Alternatives Considered
-----------------------
- **Describe each picture once, and keep only the description.** Rejected: whoever writes the description doesn't know what
  the person will ask next.
- **Send every picture with every request.** Rejected: a conversation would come to cost more with each message, and to exceed what the
  providers accept.
- **Upload with the message.** Rejected: the prompt would wait for the slowest file, and a file that can't be read would be found out
  after the person had sent it.
- **The providers' own file storage.** Rejected: each provider's is different, and the files would outlive the conversation in
  somebody else's storage.
- **Keep the uploads in Redis.** Rejected: they would be lost when Redis restarts, and a few large files would fill it.

Consequences
------------
**Positive:**

- A person shows what they mean, in the formats that they have, to any LLMClient that allows it.
- A new kind of file is one more module of the worker, and nothing else changes.

**Negative:**

- The guardrails can't read the words in a picture.
- An original picture that was larger than the prepared one is gone: the conversation keeps what the LLM saw.
- The text of a long document is sent in part, and the LLM has to open the rest.

Related ADRs
------------
- :doc:`ADR-030: Operational and Infrastructure Task Queues <030-task-queues>`
- :doc:`ADR-049: The Manifest Chooses the Media Model and Its Settings, and the LLM Only the Content <049-media>`
- :doc:`ADR-050: Toolkits <050-toolkits>`, the way in which the LLM opens an earlier file
- :doc:`ADR-051: A Prompt Compacts Its Conversation, and Its History Keeps Every Message <051-compaction>`
