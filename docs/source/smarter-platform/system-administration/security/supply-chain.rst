Supply-Chain Security
=====================

A supply-chain attack reaches a platform through something it depends on rather than through the
platform itself: a malicious release of a Python package, a typosquatted name, a package maintainer's
stolen account, a compromised base image or GitHub Action. The attacker's code then runs inside the
platform, with the platform's own permissions.

.. image:: ../../../_static/security/supply-chain-attacks.svg
   :alt: Eight common supply-chain attacks, each numbered where it enters the pipeline, from upstream
         maintainers through the registries, the build and the release to the running platform, with the
         control that stops it in Smarter. Typosquatting: names enter through a reviewed lockfile, reduced.
         Dependency confusion: one public index, exact versions and hashes, blocked. A maintainer's account
         taken over: exact pins, a 14-day cooldown and pip-audit, reduced. A tampered artifact:
         require-hashes, blocked. A hijacked CI action: actions pinned by commit SHA, blocked. A poisoned
         base image: the official image, OS updates and ECR scanning, reduced. A swapped release: Cosign
         signatures, an SBOM and provenance, blocked. A malicious plugin or extension: the signed
         registry names the publisher, and the tool worker runs its code with no credentials, reduced.

This is an assessment of Smarter's supply-chain risk, including its known weaknesses and the plan
to fix each one.

Open source and supply-chain risk
---------------------------------

Because Smarter is open source, anyone can verify its supply chain: exactly which packages it
installs, at which versions, and every control described here, in the code itself:

- the Python lockfile, `smarter/requirements/docker.txt <https://github.com/smarter-sh/smarter/blob/main/smarter/requirements/docker.txt>`__;
- the image build, the `Dockerfile <https://github.com/smarter-sh/smarter/blob/main/Dockerfile>`__
  and `build.yml <https://github.com/smarter-sh/smarter/blob/main/.github/workflows/build.yml>`__;
- the network policies, in smarter-infrastructure's
  `network_policy.tf <https://github.com/smarter-sh/smarter-infrastructure/blob/main/aws/terraform/smarter/network_policy.tf>`__.

What Smarter depends on
-----------------------

- **Python packages.** Every package in the Docker image, direct and transitive, is pinned to an
  exact version and the hashes of its files, in ``smarter/requirements/docker.txt``. This is the
  largest set of dependencies, and the one that runs with the most privilege.
- **Extensions,** third-party Python code that the platform installs at run time from the signed
  extension registry, and runs to answer tool calls (below).
- **The web console's npm packages,** in the
  `smarter-console <https://github.com/smarter-sh/smarter-console>`__ repository. They run in users'
  browsers, not on the server. The platform installs the console's built release, pinned in
  ``smarter-console-version.txt``.
- **The base image,** the official Python image, pulled from the ECR Public Gallery, with the
  operating system's latest security updates applied at each build.
- **GitHub Actions,** each pinned to a commit SHA rather than a tag, so that a moved tag can't change
  what runs in the pipeline.
- **The Helm chart's dependencies,** the MariaDB, Redis and Loki subcharts, and the third-party images
  they run, which the cluster pulls through an ECR pull-through cache.

Where a malicious dependency would run
--------------------------------------

.. image:: ../../../_static/security/supply-chain-blast-radius.svg
   :alt: A malicious dependency's install code runs inside docker build, without the workflow's AWS
         credentials, and is baked into the image. At run time it is part of the Django and Celery processes
         in every application pod, where it reaches its pod's own Secret, IAM role and Kubernetes Role, which
         hold only what that kind of pod uses, and MariaDB and Redis. Hardened containers make it hard to
         persist, and Calico blocks other namespaces and unused ports, but outbound HTTPS to any address is
         open unless the egress proxy enforces its allowlist, and DNS is a slower second way out. The tool
         worker, the split of credentials by workload and the egress proxy are in place.

**At build time.** A Python package can run code when it is installed. The image's ``pip install``
runs inside Docker's build, on GitHub's runners. That build doesn't receive the workflow's AWS
credentials, but anything the code does is written into the image that every environment then runs.

**At run time,** which is the larger exposure. A Python package runs inside the Django and Celery
processes, as part of the application. Containers and network policies don't separate it from
Smarter's own code. It can reach everything the application can:

- its pod's environment, from that kind of pod's own Secret: the database password and the Fernet key
  that encrypts Smarter Secrets in the app, the workers and the init Job, the SES SMTP password in the
  pods that send email, and the LLM providers' API keys in the init Job only;
- the AWS permissions of its pod's IAM role: Route53, ACM and LLMHost node groups in the infrastructure
  worker, and less, or nothing, elsewhere;
- its pod's Kubernetes Role: only the infrastructure worker's may write, or read Secrets;
- the database, Redis and the internet on HTTPS (below).

What protects against it today
------------------------------

- **Exact pins.** No dependency changes without a commit that changes the lockfile, which is public
  and reviewed. A malicious new release of a package isn't installed until the lockfile is updated to
  it.
- **Hashes.** The lockfile also has the sha256 of each of a release's files, its wheels and its
  sdist, which ``make python-requirements`` reads from PyPI. The Docker build installs with
  ``--require-hashes``, so a file that was replaced on PyPI, or on the way from it, fails the build,
  and so does a lockfile written without hashes. ``pip`` and ``setuptools`` are pinned and hashed
  too.
- **Pinned GitHub Actions,** by commit SHA.
- **Dependabot pull requests** for the GitHub Actions, the npm packages and the Helm chart's
  dependencies, once a release has been published for two weeks. Most malicious releases are found and
  removed from their registry within days. Security updates are proposed at once. The Python packages
  are left out on purpose: Dependabot's changes to the ``pip-compile`` lockfiles left pip unable to
  install them. A maintainer updates the Python lockfile with ``make python-requirements``, and the
  change passes the tests like any other.
- **Two weeks' wait for Python releases, too.** ``make python-requirements`` ends with
  ``make python-cooldown``, which fails when the lockfile pins a release uploaded to PyPI in the last
  14 days. The project's own packages, such as ``smarter-types``, are exempt, and a security fix that
  can't wait is allowed by name (``PYTHON_COOLDOWN_ALLOW``). See ``scripts/python_lockfiles.py``.
- **An advisory check on every pull request.** ``make python-audit`` checks the Python lockfiles
  against PyPI's and OSV's published advisories with ``pip-audit``, and the test workflow fails when
  one pins a release with a known vulnerability. It runs even when nothing in the lockfile changed,
  because new advisories are published against old releases. An advisory that doesn't reach Smarter,
  such as one in a part of a package that Smarter never imports, is ignored by its id in the
  ``Makefile``, with the reason, until the package is upgraded past it. So, for a time, is one that
  does reach Smarter but has no fixed release to upgrade to; its reason says so, and it is removed as
  soon as a fix ships.
- **Image scanning.** Every cluster pulls the release's one image from Docker Hub through its own
  Amazon ECR pull-through cache, which scans each image it stores for known vulnerabilities.
- **A signed Helm chart and a signed image.** Each release's chart and Docker image are signed with
  Cosign, with the same key, and each signature is recorded in Sigstore's public transparency log.
  Artifact Hub shows the chart's signature and the public key. See `Verifying a release`_.
- **A software bill of materials.** Each image carries an SBOM (SPDX) and a SLSA build provenance for
  each platform, attached by BuildKit at build time and covered by the image's signature. Each
  release on GitHub also has the SBOMs as files, ``smarter-<version>-amd64.spdx.json`` and
  ``smarter-<version>-arm64.spdx.json``, so that the image's contents can be checked without pulling
  it.
- **A signed extension registry.** The index of LLM tool extensions is signed, and Smarter checks the
  signature on every read, so an Extension comes from the publisher the index names. The signature
  doesn't vouch for the Extension's code: see the second weakness below, and
  :doc:`../llm-providers-and-extensions/extensions`.
- **Hardened containers.** The pods run as a non-root user, on a read-only root filesystem, with
  every Linux capability dropped. Code can't modify the installed packages or the image at run time,
  which makes it harder for an attack to persist.
- **No long-lived AWS keys in the pods,** other than the SES SMTP password. AWS permissions come from
  short-lived IRSA credentials, scoped to one environment.
- **Credentials by workload.** Each kind of pod has its own Secret, ServiceAccount, Kubernetes Role and
  IAM role, which hold only what its code uses (:doc:`ADR-038 </adr/038-tool-isolation-and-egress>`,
  phase 3). A dependency compromised in one kind of pod reaches only that pod's credentials.
- **Network policies limit movement inside the cluster.** Calico's policies keep a compromised pod
  away from other namespaces, and every pod outside the platform away from MariaDB and Redis, and
  they block outbound connections on ports the platform doesn't use. They are not an exfiltration
  control: see the first weakness below.
- **Code analysis.** CodeQL and bandit run on every change. They check Smarter's own code, not its
  dependencies.

Known weaknesses, and the plan for each
---------------------------------------

Two weaknesses remain, and the same change addresses both: the tool calls that reach hosts chosen by a
manifest author or the LLM move to a worker with no credentials, and every other pod's internet traffic
is limited to known hosts. :doc:`ADR-038 </adr/038-tool-isolation-and-egress>` gives the design,
the order of the work, and how far it has got.

Outbound HTTPS is open unless you close it
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Unless smarter-infrastructure's ``close_direct_egress`` is ``true``, the application's pods may connect
to any address on the internet on ports 443, 80, 587 and 3306. With it, they can only go through the
egress proxy, which still allows any host while its action is ``report``. smarter-sh's own deployment
closes the direct way and sets the action to ``enforce``, so a request to a host that isn't on the
allowlist is refused.

This matters because most malicious packages send what they steal with an ordinary HTTPS request, which
network policies alone don't stop. DNS lookups, which the pods need, remain a second, slower way out.

The platform can't simply close port 443, because several features call hosts that a manifest
author or the LLM chooses: API plugins, MCP clients, web search and LLM providers at custom
endpoints.

**How to close it:**

- Move the features that call arbitrary hosts (API, SQL and web search plugins, MCP clients and
  Extensions) into a worker of their own, which holds no secrets other than the ones each call needs,
  no database access and no AWS role. Available, off by default in the chart and on in smarter-sh's
  own deploy: the tool worker,
  :doc:`/smarter-framework/smarter-on-kubernetes/tool-worker`, whose network policy also keeps it
  away from every private address, the instance metadata service included.
- Limit the outbound traffic of every other pod to a list of known hosts (the LLM providers, AWS,
  GitHub), through an egress proxy in the cluster: Smokescreen,
  :doc:`/smarter-framework/smarter-on-kubernetes/egress-proxy`. It is in the chart, off by default
  (``egressProxy.enabled``). Run it in report mode for a week, to see every host that your pods contact,
  and then enforce its allowlist. DNS-aware network policies would do the same in the network, but Calico's
  open-source edition doesn't support them.
- Close the direct way out, so that code can't ignore the proxy: ``close_direct_egress`` in
  smarter-infrastructure removes ports 443, 80, 587 and 3306 from the application's pods. The tool
  worker keeps the ports that tool calls need, and email goes through the proxy, with SES's HTTPS api.

Each pod still holds its own credentials
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The platform's credentials are split by workload, but a dependency compromised in a pod still reaches
that pod's own: the app's include the database password and the Fernet key.

Extensions are the exception. An Extension's code is third-party Python, so the Extension worker, which holds
no credentials, imports it rather than the app, both to list its tools and to run them. A platform that
doesn't run the worker refuses every Extension but the *Official* ones, which the Smarter team writes, and
runs those in the app. The
registry's signature says who published an Extension, not what its code does, and its tools see what the LLM
sends them. Install only Extensions whose code you have read. See
:doc:`../llm-providers-and-extensions/extensions`.

**Plan:** run tool calls, Extensions included, in the tool worker above, which holds no credentials
(``workerTools.enabled``; smarter-sh's own deploy does). With the egress proxy enforcing, what a
dependency reads in any other pod can't leave it for an unlisted host. See
:doc:`ADR-038 </adr/038-tool-isolation-and-egress>`.

What operators can do now
-------------------------

- **Verify the release you deploy,** as below, and deploy the image by its digest, not by a tag.
- **Review the lockfile** of the release you deploy, and scan its image, or its SBOM, with your own
  tools.
- **Close the ports you don't use.** If your platform doesn't use SQL plugins, or API plugins on plain
  HTTP, remove the 3306 and 80 rules from the application's egress policy.
- **Run tool calls in the tool worker.** Apply smarter-infrastructure's network policies for it, then
  set ``workerTools.enabled``: API, SQL and MCP calls, web search and Extensions then run in a pod
  without the platform's credentials. See :doc:`/smarter-framework/smarter-on-kubernetes/tool-worker`.
- **Turn on threat detection.** Amazon GuardDuty notices unusual API calls made with the pods'
  credentials, and unusual DNS and network traffic. See "What Smarter Doesn't Provide" in
  :doc:`infrastructure`.
- **Rotate credentials** after any suspected compromise: the LLM providers' keys, the SES user's key,
  the database password, and Smarter Secrets. Keep the Fernet key, or the Secrets that are already
  stored can't be read.
- **Update regularly,** as :doc:`../operations/updates` describes, so that fixed dependencies reach
  your platform.

Verifying a release
-------------------

The project's public key is
`sigstore/artifacthub-cosign.pub <https://github.com/smarter-sh/smarter/blob/main/sigstore/artifacthub-cosign.pub>`__.
With `Cosign <https://docs.sigstore.dev/cosign/system_config/installation/>`__ installed, verify the
image you run, by its digest, and the chart:

.. code-block:: console

   curl -LO https://github.com/smarter-sh/smarter/raw/main/sigstore/artifacthub-cosign.pub
   cosign verify --key artifacthub-cosign.pub mcdaniel0073/smarter@sha256:<digest>
   cosign verify --key artifacthub-cosign.pub ghcr.io/smarter-sh/charts/smarter:<chart version>

The image's tags (``v0.49.0``, ``v0.49``, ``latest``, ...) all point to one signed digest, which
``docker buildx imagetools inspect mcdaniel0073/smarter:<version>`` prints. To read the SBOM or the
provenance from the image itself:

.. code-block:: console

   docker buildx imagetools inspect mcdaniel0073/smarter:<version> \
     --format '{{ json (index .SBOM "linux/amd64").SPDX }}'
   docker buildx imagetools inspect mcdaniel0073/smarter:<version> \
     --format '{{ json (index .Provenance "linux/amd64").SLSA }}'

Images built before signing was added have no signature or SBOM.

See also the :doc:`security-faq`.
