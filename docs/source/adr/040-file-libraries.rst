ADR-040: File Libraries
=======================

Status
------
Accepted

Context
-------
Organizations keep their images and documents where they already work: an S3 bucket, often behind CloudFront, a
shared Google Drive, OneDrive or Dropbox. An LLMClient that should show a product photo, the slide of the week or the
current policy PDF has no way to reach them today. ImageSearchPlugin finds pictures on the public web, StaticPlugin
returns text that its manifest holds, and a Vectorstore keeps the extracted text of documents that someone uploaded,
never the files themselves. Four needs follow from what operators ask for:

- **The files are private.** A bucket of training material or customer documents is not public, and a link that the
  chat shows must not turn into a public link once someone copies it.
- **Choosing which file matters.** A library of 400 photos needs a rule: a random one, the newest, the one shown least
  often, the one people open most. Some rules need to know what Smarter showed and what people opened.
- **The organization keeps its files.** Copying them into Smarter would make Smarter answerable for their retention,
  deletion, size and safety, and would leave two copies that drift apart.
- **Each provider signs in differently.** AWS grants access to another account through an IAM role. Google, Microsoft
  and Dropbox grant it through OAuth, to a person who connects their account.

Decision
--------
1. **A FileLibraryPlugin is a plugin kind of its own.** Like the other plugins, it is one tool that the LLM calls, with
   a selector, a prompt and sharing. Its spec names one ``source`` and a ``selection`` rule: ``random``, ``newest``,
   ``oldest``, ``mostShown``, ``leastShown``, ``recentlyOpened`` or ``mostOpened``. Optional filters narrow the files
   by folder prefix, extension or content type. The tool takes words to match against file names and folders, and how
   many files to return, up to a limit that the manifest sets.
2. **The files stay in the operator's own storage.** Smarter reads them and never stores a copy. It keeps only what
   it needs to choose and record: each file's key, name, size, content type and modification time, from a listing
   that ``@cache_results`` caches for the manifest's ``cacheTtl``.
3. **The first source is S3, optionally behind CloudFront, and Smarter signs in by assuming a role.** The source
   names the bucket, region, prefix and the ARN of an IAM role in the operator's account. The operator lets the
   platform's own role assume it, on the condition of an external id that Smarter generates for each plugin and shows
   in its status, as AWS recommends for a third party. No access key is ever stored. A CloudFront domain, with the
   Secret that holds its signing key, serves the files through the operator's distribution instead of from S3. A
   second source, ``platform``, reads a folder under ``stackademy/`` of the platform's own bucket with the platform's
   own credentials, so that the example plugins need no AWS setup. That folder is the only one it may read: the
   bucket also holds the platform's static files, uploads and job logs.
4. **The browser opens a file through Smarter.** The tool's result gives the LLM, for each file, its name, type and a
   link to Smarter, ``/files/<token>/``, which the chat shows as an image or a document link. The token is signed,
   names the plugin, the file and the chat session, and expires with the session. Opening it checks the token,
   records the open, and redirects to a URL that S3 or CloudFront signs for a few minutes. A copied link stops working
   when the session ends, and an open is recorded on the server, whatever chat or page the link was clicked in.
5. **Smarter records what it showed and what was opened.** Each file in a tool's result is a "shown" event, and each
   redirect an "opened" event, rows keyed by the plugin, the file's key and the chat session, beside the chat's other
   events (votes, answers to questions). The selection rules count them, and the plugin's reports show them.
6. **Google Drive, OneDrive and Dropbox follow, with OAuth.** They are further values of ``source``, built in a
   second step. A person with access connects their account in the web console, with the authorization code flow and
   PKCE that MCPClient already uses: the access and refresh tokens are kept in Secrets that Smarter creates, and
   refreshed under a lock. The same flow is written once, so that later connectors reuse it.

Alternatives Considered
-----------------------
- **A library in Smarter's own storage, which people upload to.** Rejected for now: Smarter would hold the files,
  with quotas, size limits, malware scanning, retention and deletion to answer for, and organizations would keep two
  copies. Operators who want a simple library can use a bucket of their own.
- **Give the chat the presigned or share URL directly.** Rejected: a copied link works for anyone until it expires,
  and an open could only be recorded if the chat reported it, which a page that embeds the chat may not do.
- **Access keys in a Secret.** Rejected for AWS: long-lived keys leak, and an assumed role with an external id is
  what AWS recommends for a third party. S3-compatible stores that support only keys, such as MinIO or R2, can be
  added as a source later.
- **Copy the files into a Vectorstore.** Rejected as the way to serve files: a Vectorstore keeps text for search, not
  the file to show. Loading a library's documents into a Vectorstore is a later feature that this source can feed.

Consequences
------------
**Positive:**

- An LLMClient can show an organization's own images and documents from a manifest, without code, and without
  making them public.
- Smarter never holds the files, so deleting a file in the operator's storage removes it from every chat.
- Every open is recorded, so operators see which files people use, and the selection rules can act on it.
- The OAuth flow, written once for the cloud drives, serves the connectors that come after them.

**Negative:**

- A new SAM kind is a large change: ``SAMKinds`` in smarter-types and its release, a journal migration, a broker,
  models, the web console's list, docs, example manifests, the api contract, and the SDKs.
- The platform's role must be allowed to assume roles in other accounts. That permission belongs to the workload that
  runs tool calls, which :doc:`ADR-038 <038-tool-isolation-and-egress>` keeps to the fewest credentials possible.
- A presigned URL is a credential, so neither it nor a CloudFront signature may appear in a log entry.
- Listings are cached, so a new file appears only when the cache expires, at most ``cacheTtl`` later.
- A file link works only while its chat session lasts, so a link saved from an old conversation no longer opens.

Related ADRs
------------
- :doc:`ADR-005: Manifests <005-manifests>`
- :doc:`ADR-031: Pydantic Models Over Raw JSON <031-pydantic-over-json>`
- :doc:`ADR-036: Account Hierarchy and Resource Sharing <036-account-hierarchy>`
- :doc:`ADR-038: Tool Isolation and Egress Control <038-tool-isolation-and-egress>`
