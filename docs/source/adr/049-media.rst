ADR-049: The Manifest Chooses the Media Model and Its Settings, and the LLM Only the Content
============================================================================================

Status
------
Accepted.

Context
-------
An assistant that draws a course's cover, changes a visitor's photo, reads an answer aloud or listens to a visitor
does more than one that only writes. Each of those is a call to a model that costs far more than a reply, and an
image or a recording can carry what a reply would never be allowed to say. A visitor's recording and the files that
the LLM makes are a person's content, which must not end up in public storage, in a log, or in the LLM's context as
bytes.

Decision
--------
1. **The manifest chooses everything but the content.** ``spec.config.media`` sets up images, speech and
   transcription, each with an optional Provider (the LLMClient's own by default), a model, and its settings: an
   image's size and quality, or a voice. The LLM writes only a description, a change, or a text. The Provider must
   speak OpenAI's api, and list the model, when the manifest is applied.
2. **Each is a built-in tool**, ``smarter_media_create_image``, ``smarter_media_edit_image`` and
   ``smarter_media_speak``. The edit tool names an image by its number in the conversation, counting the visitor's
   attachments and the images that the tools made, so the LLM never handles a file.
3. **What the LLM asks for passes the output guardrails first**, as the reply that it becomes, and the result is never
   cached.
4. **The files are private.** Each is kept in the platform's storage under a random token, and its url, which the
   chat shows, redirects to a short-lived presigned url. The worker records a ``PromptMedia`` row for it, and deleting
   the conversation deletes the rows, and a queued task the files.
5. **Each call is journaled under the LLMClient, and charged as ``media``**, to the LLMClient, its Provider and
   whoever pays for the prompt, once their budgets allow it. ``maxPerConversation`` caps the files of one
   conversation, counted from the thread.
6. **The microphone is the chat's.** With ``transcription``, Smarter Chat records the person and posts the recording
   to the transcription api, which returns its text. The chat puts the text in the message box, where the person
   reads and changes it before sending it, so a mistranscription is never sent unseen.

Alternatives Considered
-----------------------
- **Let the LLM choose the size, the quality or the voice.** Rejected: a steered LLM could make every image the
  largest and dearest.
- **Return images to the LLM as data.** Rejected: an image's bytes would fill the context and be billed again on
  every turn.
- **Public files.** Rejected: a visitor's photo, changed or not, is theirs.
- **Send the recording as the prompt.** Rejected: the person couldn't correct the transcription first, and every
  LLMClient's model would need to hear.
- **Keep the files for as long as the journal.** Not decided here: the files go with their conversation.

Consequences
------------
**Positive:**

- An LLMClient draws, edits, speaks and listens with no code, and within limits and costs that its manifest sets.
- The visitor's files and the LLM's are never public, and leave with their conversation.

**Negative:**

- Only Providers of OpenAI's api make media.
- A file's link leads to the file for whoever holds it, as a shared link does.
- Model prices for media are not in the catalog yet, so their charges record tokens, or seconds of audio, without a
  price.

Related ADRs
------------
- :doc:`ADR-046: A Tool Call That Needs an Approver Stops the Prompt Until One Decides <046-tool-call-approvals>`,
  which an LLMClient may apply to its media tools
- :doc:`ADR-047: The Manifest Chooses Where an Action Goes, and the LLM Only What It Says <047-actions>`, whose
  division of the manifest's choices and the LLM's this follows
