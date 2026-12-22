File Library LLMTool Plugin
===========================

Most organizations already keep the files that their people ask about somewhere: a course's slides and handouts,
a product's data sheets, a gallery of photographs. A FileLibraryPlugin lets an LLMClient show those files in a chat,
straight from where they are. Ask "can I see the week 3 slides?", and the LLM answers with a link to the PDF, or
shows the image itself.

The files stay in your own storage, and Smarter never keeps a copy. So there is nothing to upload to Smarter,
nothing to keep in step when a file changes, and nothing of yours left behind if you stop using the plugin. What
Smarter needs is permission to read the files, and this page shows how to give it exactly that much, and no more.
A FileLibraryPlugin reads an Amazon S3 bucket, optionally behind a CloudFront distribution, or a folder of the
Smarter platform's own bucket (`Files in the platform's own bucket`_).

How it works
------------

Each time the LLM calls the plugin's tool, Smarter:

1. **Lists the files** under the manifest's folder (``prefix``) in your bucket. It signs in to your AWS account by
   assuming an IAM role that you create, which trusts the Smarter platform on one condition: that Smarter presents
   the *external id* it generated for this plugin. The listing is kept for ``cacheTtl`` seconds, an hour by
   default, so a file that you add shows up within that time.
2. **Keeps the files that the filters permit**: those with one of the listed extensions, and of one of the listed
   content types, for each filter that the manifest sets.
3. **Keeps the files that best match the LLM's words**, if it passed any. A word matches when it starts one of the
   words of the file's folder or name, so ``week 3 slide`` matches ``slides/Week-3.pdf``. When no file matches every
   word, the files that match the most of them are kept.
4. **Chooses up to** ``limit`` **files**, by the manifest's ``selection`` rule (below).
5. **Returns each file's name, folder, type, size, date and link**, and records it as *shown* in the chat session.
   The LLM shows an image with Markdown's image syntax, and links to any other file.

Each link points to Smarter: ``https://<your Smarter platform>/files/<token>/``. When somebody
opens it, Smarter checks it, records the file as *opened*, and redirects the browser to a URL that S3 (or your
CloudFront distribution) signs for five minutes. So your bucket stays private, a link that somebody copies stops
working when its chat session is deleted, or after seven days at most, and every open is counted, whatever page
the chat was embedded in.

The selection rules use those counts:

========================  ============================================================================================
``selection``             Chooses
========================  ============================================================================================
``random`` (the default)  Any of the matching files, at random
``newest``                The files written most recently, e.g. this week's handout
``oldest``                The files written longest ago
``leastShown``            The files shown least often, so that every file gets its turn, e.g. a rotating gallery
``mostShown``             The files shown most often
``mostOpened``            The files that people opened most often: the most popular
``recentlyOpened``        The files that somebody opened most recently
========================  ============================================================================================

The counts cover every chat of the plugin. Files that a rule ranks alike, such as two that were never shown, come
in random order.

The manifest
------------

.. code-block:: yaml

   apiVersion: smarter.sh/v1
   kind: FileLibraryPlugin
   metadata:
     name: course_slides
     description: The slides and handouts of the course, by week.
     version: 1.0.0
     pluginClass: filelibrary
   spec:
     selector:
       directive: search_terms
       searchTerms: [slides, handout, lecture, week]
     prompt:
       provider: openai
       systemRole: You are a teaching assistant. When a student asks for course material, find it and link to it.
       model: gpt-4o-mini
       temperature: 0.5
       maxTokens: 2048
     fileLibraryData:
       source:
         s3:
           bucket: acme-course-files          # your bucket's name
           region: us-east-1                  # your bucket's region
           prefix: slides/                    # only the files in this folder; leave it out for the whole bucket
           roleArn: arn:aws:iam::111122223333:role/smarter-file-library
       selection: newest
       filters:
         extensions: [pdf, pptx]
       limit: 5
       cacheTtl: 3600

``spec.fileLibraryData`` holds:

- ``source.s3.bucket``, ``region`` and ``prefix``: where the files are. The prefix is a folder, ending with ``/``.
  Folder names in S3 are case sensitive.
- ``source.s3.roleArn``: the IAM role that you create in Step 3, below.
- ``source.s3.cloudfront``: optional, a CloudFront distribution that serves the files (see
  `Serving files through CloudFront`_).
- ``selection``: one of the rules above.
- ``filters.extensions``: only files with these extensions, e.g. ``[pdf, png]``.
- ``filters.contentTypes``: only files of these types, which their extensions decide, e.g. ``[image/*]`` for every
  kind of image, or ``[application/pdf]``.
- ``limit``: the most files that one tool call returns, from 1 to 20. The LLM may ask for fewer.
- ``cacheTtl``: how many seconds Smarter keeps the list of files, at most a day. ``0`` lists them on every call.

``smarter describe plugin <name>`` shows two read-only values in the status, which your IAM role needs:

.. code-block:: yaml

   status:
     externalId: smarter-3f1c9a0e5b7d4c2a8e6f1b0d9c7a5e3f
     platformAccountId: "444455556666"

- ``externalId`` is generated by Smarter when you first apply the plugin, and never changes. Your role accepts only
  a request that carries it.
- ``platformAccountId`` is the AWS account that the Smarter platform runs in. Your role trusts that account.

Files in the platform's own bucket
----------------------------------

Every Smarter platform has an S3 bucket of its own, which its pods already have permission to read. A plugin can show
files from the ``stackademy/`` folder of that bucket, with no bucket, role or external id of its own. Stackademy's
example plugins work this way, so that they run on every platform without any AWS setup:

.. code-block:: yaml

   fileLibraryData:
     source:
       platform:
         prefix: stackademy/syllabi/    # a folder under stackademy/
     selection: newest
     filters:
       extensions: [pdf]

``source.platform.prefix`` must start with ``stackademy/``. The platform's bucket also holds its static files,
uploads and job logs, so Smarter refuses any other folder, both when you apply the manifest and again each time
it reads the bucket. ``source`` holds exactly one of ``s3`` and ``platform``.

A platform operator puts the files in the bucket, under ``stackademy/``, e.g. with the AWS CLI:

.. code-block:: console

   aws s3 sync data/files/ s3://<your platform's bucket>/stackademy/

Setting up AWS, step by step
----------------------------

You need an AWS account, and permission in it to create S3 buckets, IAM policies and IAM roles. These steps use the
`AWS Management Console <https://console.aws.amazon.com/>`__, in your web browser. Each step also gives the
equivalent `AWS CLI <https://aws.amazon.com/cli/>`__ commands, for those who prefer them.

The steps create three things in your account:

- **a bucket**, private, that holds the files,
- **a permissions policy**, which allows reading the files in one folder of that bucket, and nothing else,
- **a role**, which the Smarter platform may assume only with your plugin's external id, and which has that policy.

Step 1: Find your AWS account id
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Your account id is a 12-digit number. In the console, click your account name in the top right corner: the menu
shows the **Account ID**. With the AWS CLI:

.. code-block:: console

   aws sts get-caller-identity --query Account --output text

These steps use ``111122223333``. Replace it with yours wherever it appears.

Step 2: Put your files in a private bucket
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

If your files are already in a bucket, skip to the next step, and note the bucket's name and region.

Otherwise, open the `S3 console <https://console.aws.amazon.com/s3/>`__, and choose **Create bucket**:

1. **Bucket name**: a name that is unique across all of AWS, in lower case, e.g. ``acme-course-files``.
2. **AWS Region**: the region nearest your users, e.g. ``US East (N. Virginia) us-east-1``. Note its code,
   ``us-east-1``.
3. **Block Public Access settings for this bucket**: leave **Block all public access** checked. Smarter reads the
   files through the role, and your readers open them through signed links, so the bucket never needs to be public.
4. Leave the other settings as they are, and choose **Create bucket**.

Open the bucket, choose **Create folder**, name it e.g. ``slides``, then open the folder and choose **Upload** to add
your files. Folders let one bucket serve several plugins, each reading its own folder.

With the AWS CLI:

.. code-block:: console

   aws s3 mb s3://acme-course-files --region us-east-1
   aws s3 cp ./slides/ s3://acme-course-files/slides/ --recursive

A new bucket blocks all public access by default.

Step 3: Apply the plugin, and read its external id
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The role's trust policy needs the plugin's external id, which Smarter generates when you first apply the plugin. And
the plugin needs the role's ARN. Since the ARN is predictable, apply the plugin first:

1. Choose the role's name, e.g. ``smarter-file-library``. Its ARN is
   ``arn:aws:iam::<your account id>:role/<its name>``, e.g. ``arn:aws:iam::111122223333:role/smarter-file-library``.
2. Write the manifest above, with your bucket, region, folder and that ARN, and apply it:

   .. code-block:: console

      smarter apply -f course-slides.yaml
      smarter describe plugin course_slides

3. Copy ``externalId`` and ``platformAccountId`` from the status at the end of ``describe``'s output.

Until the role exists, the plugin finds no files.

Step 4: Create the permissions policy
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A permissions policy says what the role may do. This one allows two things: listing the names of the files in the
folder, and reading those files. Everything else in your account, including the other folders of the bucket,
stays out of Smarter's reach.

Open the `IAM console <https://console.aws.amazon.com/iam/>`__, choose **Policies**, then **Create policy**. Choose
**JSON**, replace the text in the editor with this policy, and change ``acme-course-files`` to your bucket's name and
``slides/`` to your folder, in both places:

.. code-block:: json

   {
     "Version": "2012-10-17",
     "Statement": [
       {
         "Sid": "ListTheFolder",
         "Effect": "Allow",
         "Action": "s3:ListBucket",
         "Resource": "arn:aws:s3:::acme-course-files",
         "Condition": { "StringLike": { "s3:prefix": ["slides/*"] } }
       },
       {
         "Sid": "ReadTheFiles",
         "Effect": "Allow",
         "Action": "s3:GetObject",
         "Resource": "arn:aws:s3:::acme-course-files/slides/*"
       }
     ]
   }

Choose **Next**, name the policy, e.g. ``smarter-file-library-read``, and choose **Create policy**.

- For the whole bucket, leave out the ``Condition`` line (and the comma before it), and make the second
  ``Resource`` ``arn:aws:s3:::acme-course-files/*``.
- If the bucket encrypts its files with a KMS key of your own (**SSE-KMS** with a customer managed key, in the
  bucket's **Properties**, under **Default encryption**), add a third statement that allows ``kms:Decrypt`` on that
  key's ARN. Buckets that use S3's own encryption, the default, need nothing more.

With the AWS CLI, save the policy as ``read-policy.json``, then:

.. code-block:: console

   aws iam create-policy --policy-name smarter-file-library-read --policy-document file://read-policy.json

Step 5: Create the role
~~~~~~~~~~~~~~~~~~~~~~~

A role is an identity that somebody else may borrow, for a few minutes at a time, to do what its policy allows. Its
*trust policy* says who may borrow it: here, the Smarter platform's AWS account, and only when it presents your
plugin's external id. The external id matters because many people share one Smarter platform, and anybody who
learned your role's ARN could name it in a plugin of their own. Smarter gives each plugin an external id of its own,
and presents only that one, so your role answers your plugin alone. Security engineers call the attack that this
prevents the *confused deputy*.

In the IAM console, choose **Roles**, then **Create role**:

1. **Trusted entity type**: choose **AWS account**.
2. Under **An AWS account**, choose **Another AWS account**, and enter the ``platformAccountId`` from Step 3 as the
   **Account ID**.
3. Under **Options**, check **Require external ID**, and paste the ``externalId`` from Step 3. Leave **Require MFA**
   unchecked: Smarter is a program, and has no MFA device.
4. Choose **Next**. Find the policy from Step 4, ``smarter-file-library-read``, check it, and choose **Next**.
5. **Role name**: the name from Step 3, ``smarter-file-library``. Add a description if you like, e.g. "Lets the
   Smarter course_slides plugin read the course's slides".
6. Check that **Trust policy** looks like this, with your two values, then choose **Create role**:

   .. code-block:: json

      {
        "Version": "2012-10-17",
        "Statement": [
          {
            "Effect": "Allow",
            "Principal": { "AWS": "arn:aws:iam::444455556666:root" },
            "Action": "sts:AssumeRole",
            "Condition": { "StringEquals": { "sts:ExternalId": "smarter-3f1c9a0e5b7d4c2a8e6f1b0d9c7a5e3f" } }
          }
        ]
      }

``arn:aws:iam::444455556666:root`` means "the AWS account 444455556666", not one person in it: within that account,
only an identity whose own policy allows it may assume your role. On a Smarter platform, that is the platform's
application.

With the AWS CLI, save the trust policy above, with your values, as ``trust-policy.json``, then:

.. code-block:: console

   aws iam create-role --role-name smarter-file-library --assume-role-policy-document file://trust-policy.json
   aws iam attach-role-policy --role-name smarter-file-library \
     --policy-arn arn:aws:iam::111122223333:policy/smarter-file-library-read

If you chose a different role name, change the plugin's ``roleArn`` to match, and apply it again.

Step 6: Try it
~~~~~~~~~~~~~~

Add the plugin to an LLMClient's ``plugins``, and ask for a file in its chat, e.g. "Show me the slides for week 1".
In the workbench, the Console shows the tool call and the files that it returned. Open one of the links: the file
appears in your browser, from a URL that expires five minutes later.

Smarter's sessions in your role are named ``smarter-file-library``. Your account's
`CloudTrail <https://console.aws.amazon.com/cloudtrail/>`__ event history records each one under that name, as an
``AssumeRole`` event, if you want to see when the platform read your bucket.

To withdraw Smarter's access at any time, delete the role, or remove the policy from it. The plugin then finds no
files.

When the plugin finds no files
------------------------------

The plugin returns an empty list rather than an error, and logs a warning that says why. In the workbench, read it
in the **Server Logs** tab.

- **"is not authorized to perform: sts:AssumeRole"**, or **AccessDenied** for ``AssumeRole``: the role doesn't
  trust this request. Check, in the role's **Trust relationships** tab, that the account id is the
  ``platformAccountId``, and the external id is exactly the plugin's ``externalId``; that the plugin's ``roleArn``
  names the role, with your account id; and, if you deleted the plugin and applied it again, that you updated the
  trust policy, since a new plugin has a new external id.
- **AccessDenied** for ``ListObjectsV2``: the role may not list the folder. Check that the policy names the bucket,
  and that its ``s3:prefix`` is the plugin's ``prefix`` followed by ``*``.
- **No warning, but no files**: Smarter could list the folder, but nothing matched. Check the folder's name and its
  case, the ``extensions`` and ``contentTypes`` filters, and whether files that you added are newer than the
  ``cacheTtl``.
- **A link answers "This file is not available right now"**: Smarter found the file, but could not sign its URL.
  The warning in the log says why. A link that answers "Page not found" is older than seven days, or its chat
  session was deleted, or the file is outside the plugin's folder or filters since you changed them.
- **A link opens, but the browser shows AccessDenied from S3**: Smarter signed the URL, but the role may not read
  the file. The usual cause is a KMS key that the role may not use (see Step 4).

Serving files through CloudFront
--------------------------------

If your files are already served by an Amazon CloudFront distribution, for its caching near your readers or its
custom domain, the plugin can send readers through it. Smarter still lists the files through the role. But each link
then redirects to a CloudFront URL that Smarter signs with a private key of yours, and CloudFront checks the
signature with the matching public key. The bucket stays private: only CloudFront may read it.

1. **Make a key pair**, on your computer, with `OpenSSL <https://www.openssl.org/>`__. CloudFront requires an RSA
   key of 2048 bits:

   .. code-block:: console

      openssl genrsa -out private_key.pem 2048
      openssl rsa -pubout -in private_key.pem -out public_key.pem

2. **Give CloudFront the public key.** In the `CloudFront console <https://console.aws.amazon.com/cloudfront/>`__,
   under **Key management**, choose **Public keys**, then **Create public key**. Paste the contents of
   ``public_key.pem``, and create it. Note its **ID**, e.g. ``K2JCJMDEHXQW5F``. Then, under **Key groups**,
   create a key group that contains it.
3. **Restrict the distribution to signed URLs.** Open the distribution's **Behaviors** tab, edit the behavior that
   serves the files, and set **Restrict viewer access** to **Yes**, with **Trusted key groups**, and the key group
   from the previous step.
4. **Let only CloudFront read the bucket.** If the distribution's origin is your bucket without an origin access
   control, edit the origin, choose **Origin access control settings (recommended)**, and create a control for the
   bucket. The console then offers a bucket policy: copy it, and paste it into the bucket's **Permissions** tab,
   under **Bucket policy**.
5. **Store the private key in a Smarter Secret**, so that it never appears in a manifest:

   .. code-block:: yaml

      apiVersion: smarter.sh/v1
      kind: Secret
      metadata:
        name: course_files_cloudfront_key
        description: The private key that signs the course files' CloudFront urls.
        version: 1.0.0
      spec:
        config:
          value: |
            <every line of private_key.pem, from its first to its last, indented like this one>

   Paste the whole file under ``value: |``, including its first and last lines, which mark the start and end of
   the key. Apply it with ``smarter apply -f``, then delete ``private_key.pem`` from your computer.

6. **Add the distribution to the plugin**, and apply it again:

   .. code-block:: yaml

      source:
        s3:
          bucket: acme-course-files
          region: us-east-1
          prefix: slides/
          roleArn: arn:aws:iam::111122223333:role/smarter-file-library
          cloudfront:
            domain: d111111abcdef8.cloudfront.net   # or the distribution's own domain, e.g. files.example.com
            keyPairId: K2JCJMDEHXQW5F               # the public key's ID, from step 2
            privateKey: course_files_cloudfront_key # the name of the Secret, from step 5

The file's path on the distribution is its key in the bucket, so the distribution's origin must be the bucket's
root, with no **Origin path**.

Security notes
--------------

- Smarter holds **no AWS key of yours**. It borrows the role for fifteen minutes at a time, the least that AWS
  allows, and only for this plugin, whose external id nobody else has.
- The role may **only read** the files of one folder. Smarter never changes your bucket.
- **The bucket stays private.** Readers download a file through a URL that works for five minutes, and only after
  following a link that Smarter signed for their chat session.
- Smarter **never logs** the signed URLs, and its links carry no credential: each is good only for redirecting to
  one file, until its chat session ends.
- An answer that used the plugin is never cached for the next person who asks the same, since its links belong to
  one chat session.
- The plugin's tool call runs in the Smarter application, which holds the platform's own AWS role, and not in the
  isolated sandbox of the plugins that reach the open internet. It reaches only AWS's own APIs: STS, to assume your
  role, and S3.

Platform administrators: the Smarter application's role must be allowed to assume roles in other accounts. See
:doc:`/smarter-platform/system-administration/security/infrastructure`.

Technical References
--------------------

- Class Reference: :py:class:`smarter.apps.backoffice.llmtool.plugin.file_library.FileLibraryPlugin`
- Django ORM Model: :py:class:`smarter.apps.backoffice.llmtool.models.PluginDataFileLibrary`
- What was shown and opened: :py:class:`smarter.apps.backoffice.prompt.models.FileEvent`
- The link: :py:class:`smarter.apps.backoffice.llmtool.views.file_library.FileLibraryFileView`
- Reading the bucket: :py:mod:`smarter.apps.core.infrastructure.services.remote_storage`
- :doc:`SAM Broker <../sam/brokers/file-library-plugin>`
- :doc:`SAM Pydantic Class Reference <../sam/models/file-library-plugin>`
- :doc:`ADR-040: File Libraries </adr/040-file-libraries>`

.. automodule:: smarter.apps.backoffice.llmtool.plugin.file_library
    :members:
    :undoc-members:
    :show-inheritance:
