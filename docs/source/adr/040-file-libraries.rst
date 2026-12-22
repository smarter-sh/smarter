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
6. **Cloud drives are further values of** ``source``, Dropbox, OneDrive and Google Drive so far, and more can
   follow, each a module of its own. A drive names one folder, and the plugin lists it with its subfolders, up to
   the same cap on files as a bucket. Filters, selection rules, ``limit``, ``cacheTtl`` and the shown and opened
   events work as for S3. Each drive signs in the way its provider suits best, and opens a file either by
   redirecting to a temporary url or by streaming it, as below.

   - **A drive that signs in with OAuth**, Dropbox and OneDrive so far, does so through an app that the operator registers with the provider: the
     manifest names its client id and the Smarter Secret that holds its client secret. A person with access to the
     folder authorizes the plugin from the console, with the authorization code flow and PKCE that MCPClient uses.
     The provider's endpoints are fixed and well known, so there is no discovery and no dynamic registration. The
     access and refresh tokens are Secrets of the plugin's owner that Smarter creates, refreshed under a lock. The
     token storage, the refresh lock and the code exchange are written once, in the secret app, and MCPClient and
     every drive that signs in with OAuth use them. Dropbox asks for ``files.metadata.read files.content.read`` and an offline refresh
     token; OneDrive asks Microsoft's identity platform for ``Files.Read.All offline_access``.
   - **Google Drive signs in with a service account**, not OAuth, and a later drive may do the same. The operator shares the folder with the service
     account's email, and keeps its JSON key in a Smarter Secret that the manifest names, as CloudFront's private key
     is named. Smarter signs a token request with the key, for ``drive.readonly``. A person's OAuth consent would need
     that scope too, and Google classes it as restricted: an app that asks people for it must pass Google's
     verification and a CASA security assessment, and an unverified app in testing mode gets refresh tokens that
     expire after seven days, which would stop every plugin within a week.
   - **Opening a Dropbox file redirects**, as S3 does, to a temporary link that Dropbox makes for four hours.
     **Opening a OneDrive or Google Drive file streams it through Smarter**, with the provider's content type, up to
     50 MB a file; a larger file answers with an error that says so. OneDrive's pre-authenticated download urls are
     retired on 2027-04-01, after which a download needs the bearer token, which must never reach the browser.
     Google has no unauthenticated download url for a private file, and exports a Google Doc, Sheet or Slides file
     on request, to PDF, or a Sheet to Excel's ``.xlsx``. The cap keeps one link from tying up an application process,
     and its memory, for long. Streaming runs only in the app's ``/files/<token>/`` view, which already reads the
     database; the listing runs where the S3 listing runs, in the app's tool call.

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
- The OAuth token storage, refresh lock and code exchange, shared with MCPClient, serve the connectors that come
  after the drives.
- Google Drive needs no consent screen, no Google verification and no refresh token that expires: sharing a folder
  with the service account's email is the whole grant, and removing it withdraws it.
- A new drive is a module of its own, registered by its source, on top of what every drive shares.

**Negative:**

- A new SAM kind is a large change: ``SAMKinds`` in smarter-types and its release, a journal migration, a broker,
  models, the web console's list, docs, example manifests, the api contract, and the SDKs.
- The platform's role must be allowed to assume roles in other accounts. That permission belongs to the workload that
  runs tool calls, which :doc:`ADR-038 <038-tool-isolation-and-egress>` keeps to the fewest credentials possible.
- A presigned URL is a credential, so neither it nor a CloudFront signature may appear in a log entry.
- Listings are cached, so a new file appears only when the cache expires, at most ``cacheTtl`` later.
- A file link works only while its chat session lasts, so a link saved from an old conversation no longer opens.
- Files of a drive that streams, OneDrive and Google Drive so far, pass through the application, which spends its bandwidth and a process for the
  length of each download, and refuses files over 50 MB, which those readers open in the drive itself.
- A plugin of a drive that signs in with OAuth reads what the person who authorized it may read, and stops working when that person
  revokes the app or leaves the organization, until somebody authorizes it again.
- A Google service account's JSON key is a long-lived credential. It lives only in a Smarter Secret, and the
  operator rotates it in Google Cloud.

Related ADRs
------------
- :doc:`ADR-005: Manifests <005-manifests>`
- :doc:`ADR-031: Pydantic Models Over Raw JSON <031-pydantic-over-json>`
- :doc:`ADR-036: Account Hierarchy and Resource Sharing <036-account-hierarchy>`
- :doc:`ADR-038: Tool Isolation and Egress Control <038-tool-isolation-and-egress>`
