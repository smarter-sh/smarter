---
name: smarter-sphinx-docs
description: Use when adding or editing Smarter's Sphinx documentation in docs/source (published to docs.smarter.sh), e.g. a page for a new SAM resource, its autodoc technical reference, or prose about a new feature. Covers page structure, headings, toctrees, autodoc pages, the evergreen-prose rule, and how to verify without running the 20-minute build.
---

# Smarter Sphinx Documentation

The docs live in `docs/source/` and are built by Sphinx with the Read the Docs
theme. They use autodoc, napoleon, `sphinx_autodoc_typehints`,
`sphinxcontrib_django`, `sphinxcontrib.autodoc_pydantic`, and `sphinx_design`
(see `docs/source/conf.py`). They're published to https://docs.smarter.sh.

## Don't build the docs to verify

A full build (`make sphinx-docs`) takes about **20 minutes**. Don't run it.
The docs are built and published only from the `main` branch, so a local build
is never part of the work, however fast it gets. Verify instead:

```console
skills/smarter-sphinx-docs/scripts/check-docs.sh docs/source/smarter-resources/smarter-widget.rst docs/source/smarter-resources/widget/*.rst
```

[scripts/check-docs.sh](scripts/check-docs.sh) checks that:

- **Every `:doc:` target and toctree entry exists** as a `.rst` file, relative
  to the referring page (or absolute from `docs/source/` with a leading `/`).
- **Every `literalinclude` and `include` target exists.** The script makes the
  same shallow clone of smarter-sh/example-manifests into
  `docs/source/_example-manifests/` that `conf.py` makes at build time, when
  it's missing, so those includes resolve.
- **Every autodoc target imports**, with Django set up, in the smarter-api
  container.

To check only the autodoc targets of every page on the host, without the
containers, run `python docs/source/lint.py` from the repository root, with the
virtual environment active. It sets up Django as `conf.py` does, and exits 1 if
any target fails to import.

Then read the page yourself to check that it's well-formed: heading underlines
at least as long as the title, a blank line after each directive, and code-block
content indented consistently.

The user builds the docs themselves.

## Where things go

| Content                                                                                          | Location                                                                                                                                                                        |
| ------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A resource kind (user guide plus technical reference)                                            | `docs/source/smarter-resources/smarter-<kind>.rst`, listed in its group's toctree, below, and in the tables of `docs/source/smarter-resources.rst`                              |
| A Django app                                                                                     | An entry in the toctree of its group: `docs/source/smarter-frontoffice.rst`, `smarter-backoffice.rst` or `smarter-core.rst`, which match the folders of `smarter/smarter/apps/` |
| Its autodoc pages                                                                                | `docs/source/smarter-resources/<app>/*.rst` (admin, api, models, serializers, tasks, views, `manifest/models`, ...)                                                             |
| Platform features (web console, deployment, ...)                                                 | `docs/source/smarter-platform/`                                                                                                                                                 |
| What programmers build with (API, CLI, OpenAPI, SDKs, Smarter Chat, integrations, extensibility) | `docs/source/smarter-framework/`, listed in `docs/source/smarter-framework.rst`                                                                                                 |
| Developing Smarter itself (architecture, guides, Python reference)                               | `docs/source/smarter-framework/`, listed in `docs/source/smarter-development.rst`                                                                                               |
| Architecture decisions                                                                           | `docs/source/adr/`                                                                                                                                                              |
| Example manifests served as files                                                                | `docs/source/example-manifests/`                                                                                                                                                |
| A platform example manifest, shown on a page                                                     | `.. literalinclude:: /_example-manifests/<folder>/<file>.yaml`, from the clone of smarter-sh/example-manifests                                                                  |

## Resource page structure

Copy `smarter-resources/smarter-guardrail.rst` (complete) or
`smarter-resources/smarter-custom-domain.rst` (compact):

```rst
Smarter <Kind>
==============

Overview
--------
What it is, who uses it, and why: plain language, for a reader new to Smarter.

How It Works
------------
The lifecycle, managed with the smarter CLI (console code-block) and the web console.

The Manifest
------------
A complete, valid yaml code-block, followed by notes on spec fields and the read-only status.

<Topic sections>
----------------
For example: Verification, Strategies, Built-in <Kinds>, Security Notes.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   <app>/models
   <app>/manifest
   ...
```

Headings: `=` for the page title, `-` for sections, then `~` and `^` below
that. Every page must be in a toctree, or Sphinx warns,
and in only one, or the sidebar shows it in the wrong place.

**Every landing page opens with a summary.** A landing page is one with a toctree, i.e. one that has pages below it, the
Python reference included. Between its title and its first section or toctree, it says what the subject is, lists its
features, each linked to its page, and adds what a reader must know, such as who may use it. A person or an AI should
understand the subject from that text alone, without opening the pages below. Never publish a title with a bare toctree.
See `smarter-framework/smarter-api/code.rst`.

**Document each Python object on one page.** A warning fails the build in `publish.yml`, and the site then keeps its old
pages. Two pages with the same autodoc target cause one, "duplicate object description": give one of them `:no-index:`.

Autodoc pages are short:

```rst
Pydantic Models
================

.. automodule:: smarter.apps.backoffice.guardrail.manifest.models.guardrail.spec
    :members:
    :undoc-members:
    :show-inheritance:
```

## Writing rules

- **Load `smarter-writing` for any page or section of prose.** It sets the standard for introductions,
  paragraphs and the choice of detail, and for stating facts affirmatively.
- **Reuse the example that the neighboring pages use**, e.g. the weather Extension and its `get_weather`
  tool on every Extension page.
- **Evergreen prose, no "what's new" sections.** Don't add "New in 0.18" or
  release-specific sections. Weave a new feature into the existing text where its
  topic belongs (security, teams, infrastructure, resources). Related features
  don't need to be presented together. The dashboard's What's New widget, not
  the docs, carries the release framing.
- **Installing, deploying and operating Smarter is documented only in the Platform Administration
  Guide** (`smarter-platform/`): the infrastructure, smarter-deploy, Helm, secrets, updates, backups,
  scaling. The developer reference (`smarter-framework/developer-reference/devops/`) covers only the
  project's own pipeline (tests, the release build, semantic-release, branches) and links to the guide
  for the rest. Don't repeat an operator topic there.
- Write for a reader new to Smarter, and perhaps new to Django. Define terms on
  first use, and link to the resource pages with `:doc:`.
- **Every example must be true.** Check it against the code and its tests,
  or run it. Manifests must use the field names and casing the Pydantic
  models accept (`domainName`, not `domain_name`).
- **Example manifests are not in this repository.** They live in
  [smarter-sh/example-manifests](https://github.com/smarter-sh/example-manifests)
  (one folder per kind). Show one with
  `.. literalinclude:: /_example-manifests/<folder>/<file>.yaml` (Sphinx's
  source-root-absolute form, which also works in docstrings), followed by a
  link to it: ``From `<folder>/<file>.yaml <https://github.com/smarter-sh/example-manifests/blob/main/<folder>/<file>.yaml>`__ in the :doc:`example manifests repository </smarter-framework/smarter-manifests/example-manifests>`.``
  `conf.py` clones the repository into `docs/source/_example-manifests/`
  (git-ignored). Never include from an app's `data/` folder: there is none.
- Use `double backticks` for literals, field names, and commands, and
  `.. code-block:: console | yaml | python` for examples.
- **The docs are technical documentation, not marketing.** An installation page tells the reader how to
  install Smarter. Never open a page with, or restructure it around, hosting partners or why to use
  Smarter. "Keep the docs consistent with a blog article" means fixing contradictions and adding a link
  where it fits, such as the hosting callout in `smarter-platform/installation.rst`, not reprinting the
  article.
- Keep the docs consistent with the code. When behavior changes, update the
  page in the same change.
- Python API documentation comes from docstrings. Fix a bad API page in the
  docstring, not the `.rst`. See `smarter-docstrings`.

## The ecosystem page and its diagram

`docs/source/smarter-framework/open-source-packages.rst` showcases every open-source package of the
Smarter Project: what it is, the registry it's published on, how to install it,
and its docs page. An SVG diagram of the same packages,
`docs/source/_static/smarter-ecosystem.svg`, is on `docs/source/smarter-framework.rst`.
[scripts/ecosystem-diagram.py](scripts/ecosystem-diagram.py) draws it. When a
package is published, renamed or moved to another registry, update both the
page's tables and the diagram:

```console
skills/smarter-sphinx-docs/scripts/ecosystem-diagram.py
rsvg-convert -w 1500 docs/source/_static/smarter-ecosystem.svg -o <scratchpad>/eco.png
```

Read the PNG before you finish: text that runs past a card's edge, or a badge
that touches it, is easy to miss in the SVG source. Hand-edit the script, never
the SVG.

The settings diagram, `docs/source/_static/settings-data-flow.svg`, at the top of
`docs/source/smarter-platform/configuration.rst`, shows how the settings are
initialized: from the sources (GitHub Actions secrets, Kubernetes Secrets, the
Helm chart, `.env`, the overrides file), through the environment and
`smarter_settings`, to Django's settings. [scripts/settings-diagram.py](scripts/settings-diagram.py)
draws it. Update it when that flow changes, e.g. a new source, or a settings
module, and read the rendered PNG the same way:

```console
skills/smarter-sphinx-docs/scripts/settings-diagram.py
rsvg-convert -w 1875 docs/source/_static/settings-data-flow.svg -o <scratchpad>/settings.png
```

The three diagrams of the infrastructure security page,
`docs/source/smarter-platform/system-administration/security/infrastructure.rst`, are in
`docs/source/_static/security/`: the network traffic, the pod network policies
(Calico) and the AWS identities (IRSA and the remaining IAM users).
[scripts/security-diagrams.py](scripts/security-diagrams.py) draws them, one
function each. They describe smarter-infrastructure's Terraform and the Helm
chart, so update them when the VPC, the ingress, a network policy or an IAM
role changes, and read each rendered PNG:

```console
skills/smarter-sphinx-docs/scripts/security-diagrams.py
rsvg-convert -w 1875 docs/source/_static/security/network-traffic.svg -o <scratchpad>/network-traffic.png
```

The stack diagram, `docs/source/_static/smarter-stack.svg`, at the top of
`docs/source/smarter-platform.rst`, shows every layer of a deployed platform:
the chart's pods, the environment's subsystems (the chart's dependencies), the
cluster's subsystems, the node groups and EKS add-ons, the VPC and the AWS
services outside it. [scripts/stack-diagram.py](scripts/stack-diagram.py) draws
it, with the same `Diagram` class. Update it when a pod, a chart dependency, a
cluster-wide Helm release, a node group or an add-on is added or removed:

```console
skills/smarter-sphinx-docs/scripts/stack-diagram.py
rsvg-convert -w 1875 docs/source/_static/smarter-stack.svg -o <scratchpad>/smarter-stack.png
```

The two deployment diagrams are in `docs/source/_static/deployment/`. `release-and-deploy.svg`, on
`smarter-platform/system-administration/operations/automated-deployments.rst`, shows who runs what:
smarter-sh/smarter releases one image and one chart for everyone and deploys nothing; your
smarter-infrastructure builds a cluster per region and a namespace per environment; your
smarter-deploy deploys each release to every environment. `aws-request-path.svg`, in Step 2 of
`smarter-platform/installation/production-deployment.rst`, follows a request from the delegated
Route53 zones through CloudFront or the load balancer, Traefik and the Ingresses to the pods. Both
are drawn for any operator, with example.com, an installation named `acme` and made-up regions:
never the project's own hosts, installations or regions.
[scripts/deployment-diagrams.py](scripts/deployment-diagrams.py) draws them, with the same `Diagram`
class. Update them when the Build or Deploy workflows, smarter-infrastructure's layout, the zones it
delegates or the ingress path change:

```console
skills/smarter-sphinx-docs/scripts/deployment-diagrams.py
rsvg-convert -w 1875 docs/source/_static/deployment/aws-request-path.svg -o <scratchpad>/aws-request-path.png
```

The harness illustration, `docs/source/_static/harness.svg`, at the top of
`docs/source/smarter-resources/smarter-harness.rst`, shows one prompt through
`SmarterHarness.harness()`: its five steps, the answers that skip the LLM, the tool calls that wait for a person or an
approver, the `ProviderApi`s, the toolkits, and the `lifecycle/` and `base/` mixins.
[scripts/harness-diagram.py](scripts/harness-diagram.py) draws it, with drawing code of its own. Update it when a step,
an early exit, a kind of wait, a `ProviderApi` or a toolkit loader changes:

```console
skills/smarter-sphinx-docs/scripts/harness-diagram.py
rsvg-convert -w 2100 docs/source/_static/harness.svg -o <scratchpad>/harness.png
```

The tool runner's diagram, `docs/source/_static/tool-runner.svg`, at the top of
`docs/source/smarter-resources/llmtool/runner.rst`, shows how an LLM tool call is
resolved in the app, run by the tool runner (`smarter.apps.backoffice.llmtool.runner`) and
returned. [scripts/tool-runner-diagram.py](scripts/tool-runner-diagram.py) draws
it, with the `Diagram` class of `security-diagrams.py`, which it loads from
beside it rather than copying. Update it when a kind of tool moves behind the
runner (`TOOL_EXECUTORS`), or the runner moves into a worker (ADR-038):

```console
skills/smarter-sphinx-docs/scripts/tool-runner-diagram.py
rsvg-convert -w 1875 docs/source/_static/tool-runner.svg -o <scratchpad>/tool-runner.png
```

The three diagrams of ADR-038's phase 0, `docs/source/adr/038-tool-isolation-and-egress.rst`,
are in `docs/source/_static/adr-038/`: the credentials each workload holds and uses (a matrix),
who writes to the cluster and the cloud, and the hosts each process contacts.
[scripts/adr-038-diagrams.py](scripts/adr-038-diagrams.py) draws them, with the same `Diagram`
class. Update them when a workload's credentials, Kubernetes or AWS calls, or outbound hosts
change, or when a phase of ADR-038 changes what they show:

```console
skills/smarter-sphinx-docs/scripts/adr-038-diagrams.py
rsvg-convert -w 1875 docs/source/_static/adr-038/credentials.svg -o <scratchpad>/credentials.png
```

ADR-030's two diagrams, `docs/source/adr/030-task-queues.rst`, are in
`docs/source/_static/adr-030/`: the queues as built (who sends tasks, the three queues, each
worker, and the tasks that still sleep), and who can reach Redis and what that allows.
[scripts/adr-030-diagrams.py](scripts/adr-030-diagrams.py) draws them. Update them when a task,
a queue, a worker, a Beat entry or Redis's access control changes, or a security rule of
ADR-030 is implemented. ADR-016's map of the security controls, `docs/source/adr/016-security.rst`,
is `docs/source/_static/adr-016/controls.svg`, drawn by
[scripts/adr-016-diagrams.py](scripts/adr-016-diagrams.py) from its `CONTROLS` list. Update it
when a security control is added or a gap closes, with the ADR's inventory:

```console
skills/smarter-sphinx-docs/scripts/adr-030-diagrams.py
skills/smarter-sphinx-docs/scripts/adr-016-diagrams.py
rsvg-convert -w 1875 docs/source/_static/adr-030/queues.svg -o <scratchpad>/queues.png
```

Every top-level page of the sidebar has a professional graphic inside the fold: right after its first paragraph, and
wider than it is tall. On `docs/source/smarter-resources.rst` it is `docs/source/_static/smarter-resources.svg`, which
shows what an organization gains by building on Smarter's resources, with the SAM kinds behind each benefit.
[scripts/resource-value-diagram.py](scripts/resource-value-diagram.py) draws it from its `BENEFITS` list, with the
functions of `proxy-diagrams.py`. Update it when a kind is renamed or a benefit changes:

```console
skills/smarter-sphinx-docs/scripts/resource-value-diagram.py
rsvg-convert -w 1500 docs/source/_static/smarter-resources.svg -o <scratchpad>/smarter-resources.png
```

Six more pages open with a picture in `docs/source/_static/landing/`, and
[scripts/landing-page-diagrams.py](scripts/landing-page-diagrams.py) draws them, one function each. A new course design,
case study or app changes its picture too:

| Picture            | Page                                            | Shows                                                  |
| ------------------ | ----------------------------------------------- | ------------------------------------------------------ |
| `student-path.svg` | `smarter-instructor.rst`                        | A student's path from a first class to live production |
| `course-map.svg`   | `smarter-instructors/example-courses/index.rst` | Every course design, by subject                        |
| `case-studies.svg` | `case-studies/index.rst`                        | Each case's problem and solution                       |
| `front-office.svg` | `smarter-frontoffice.rst`                       | A chat, and what people do in the front office         |
| `back-office.svg`  | `smarter-backoffice.rst`                        | The work between a question and its answer             |
| `core.svg`         | `smarter-core.rst`                              | The questions that the core answers for every resource |

```console
skills/smarter-sphinx-docs/scripts/landing-page-diagrams.py
rsvg-convert -w 1400 docs/source/_static/landing/core.svg -o <scratchpad>/core.png
```

The pages of the front-office and back-office apps open with a picture of what the resource is for, in
`docs/source/_static/resources/`: `app-builder`, `catalog`, `interview`, `llmclient`, `api`, `connection`, `guardrail`,
`mcpclient`, `mcpserver`, `orchestrator`, `prompt`, `provider`, `database`, `file-store` and `visitor`.
[scripts/resource-page-diagrams.py](scripts/resource-page-diagrams.py) draws them, and its docstring says which function
draws which. Each states a claim, so check it against the code when the resource changes, e.g. when an Orchestrator gains a
strategy (`voting` and `debate` are left out because the runtime refuses them) or a Guardrail a stage. The picture goes
after the page's first paragraph, or its first sentences if the paragraph is long, so that it is inside the fold:

```console
skills/smarter-sphinx-docs/scripts/resource-page-diagrams.py
rsvg-convert -w 1200 docs/source/_static/resources/guardrail.svg -o <scratchpad>/guardrail.png
```

The Proxy page, `docs/source/smarter-resources/smarter-proxy.rst`, is the landing page of the
Proxy as a product of its own: an organization can install Smarter for the Proxy alone. Its five
illustrations, in `docs/source/_static/proxy/`, are redrawn from the blog post "Getting Started
With the Smarter Proxy", in its look: one route for every team's traffic, the six steps on every
request (the page's How It Works, in the same order), what you control, sample budgets, and the
platform's layers above the Proxy. [scripts/proxy-diagrams.py](scripts/proxy-diagrams.py) draws
them. Update them when the Proxy's steps, controls or the layers above it change. Prices and
hosting offers from the blog post stay out of the docs:

```console
skills/smarter-sphinx-docs/scripts/proxy-diagrams.py
rsvg-convert -w 1680 docs/source/_static/proxy/six-steps.svg -o <scratchpad>/six-steps.png
```

The account permissions diagram, `docs/source/_static/account-permissions.svg`, in
`docs/source/smarter-platform/system-administration/accounts-and-access/account-management.rst`, is the main tool for
explaining accounts to new staff users: which accounts they can change, and whose resources each account can use.
[scripts/account-permissions-diagram.py](scripts/account-permissions-diagram.py) draws it, with the functions of
`case-study-diagrams.py`. Update it when either rule changes (ADR-036), and keep its words few:

```console
skills/smarter-sphinx-docs/scripts/account-permissions-diagram.py
rsvg-convert -w 1200 docs/source/_static/account-permissions.svg -o <scratchpad>/account-permissions.png
```

Five more pictures in the same look each explain one page to a new reader, and
[scripts/resource-diagrams.py](scripts/resource-diagrams.py) draws them, one function each. Update one when the rule that
it shows changes:

| Picture, in `docs/source/_static/` | Page                        | Shows                                                             |
| ---------------------------------- | --------------------------- | ----------------------------------------------------------------- |
| `guardrail-pipeline.svg`           | `smarter-guardrail.rst`     | The order in which guardrails run, and what a block does          |
| `prompt-charges.svg`               | `cost-accounting.rst`       | What a prompt is charged to, and how a used-up budget stops it    |
| `user-roles.svg`                   | `user-management.rst`       | What a user, account admin, staff user and superuser can do       |
| `custom-domain-setup.svg`          | `smarter-custom-domain.rst` | Who does what to set up a custom domain                           |
| `llmtool-kinds.svg`                | `smarter-llmtool.rst`       | Every kind that gives an LLM a tool, and the kinds that those use |

```console
skills/smarter-sphinx-docs/scripts/resource-diagrams.py
rsvg-convert -w 1200 docs/source/_static/user-roles.svg -o <scratchpad>/user-roles.png
```

- **List only what's published.** Check each package on its registry before you
  list it there (`registry.npmjs.org/<name>`, `pypi.org/pypi/<name>/json`,
  `proxy.golang.org/<module>/@latest`, Docker Hub's and Artifact Hub's APIs).
  A package that's only on GitHub gets the GitHub badge, not npm or PyPI.
- **Copy install commands from the package's own README**, e.g. the CLI's
  Homebrew, APT and Chocolatey steps from smarter-cli.
- When a package gets its own docs site, add it to `intersphinx_mapping` in
  `conf.py` too, to `llms.txt`, and to the "Related Documentation" toctree in the `docs/source/index.rst`
  of every site (smarter, smarter-python, smarter-types, cache-results), which link to each other.

## ADRs

One decision each, in Michael Nygard's format, in `docs/source/adr/NNN-<slug>.rst`
and `adr.rst`'s toctree. Read `adr/000-intro.rst` first.

- **Sections, in order:** Status, Context, Decision, Alternatives Considered,
  Consequences (**Positive:** and **Negative:** lists), Related ADRs.
- **State the rule and the forces behind it**, not how the code came to be.
  Keep them brief: a few sentences per section.
- **Related ADRs** use `:doc:` (`` - :doc:`ADR-001: Django <001-django>` ``), not
  Markdown links, which render as literal text.
- **Never rewrite a decision.** Add an ADR that supersedes it, and set the old
  one's Status to `Superseded by ADR-NNN`.

## Publishing and the site's AWS resources (`terraform/docs/`)

`make sphinx-publish` uploads `docs/build/html` to the `docs.smarter.sh`
bucket and invalidates the CloudFront distribution, both read from the
Terraform stack's outputs, as in smarter-python, smarter-types and
cache-results. The user publishes; publish yourself only when asked.

`.github/workflows/publish.yml` builds and publishes the docs of each release,
after `build.yml` releases it, signed in to AWS through GitHub's OIDC token as
the `smarter-docs-publisher` role (`terraform/docs/github_actions.tf`), in the
`docs` environment. Its build is incremental: it caches `docs/build`
and the venv, and `scripts/.github/workflows/publish/sphinx_cache_mtimes.py` sets the files that haven't
changed (by git blob id) to an old time, so that Sphinx reads only the changed
pages again. Keep anything that changes from build to build out of the config
values that Sphinx re-reads every page for (`release`, `version`,
`rst_epilog`, `rst_prolog` and most others), and out of those that it rewrites
every page's HTML for (`html_title`, `html_context`). That is why the release tag
is only on the landing page.

The site's resources were made by hand in the AWS console, then adopted into
Terraform in `terraform/docs/` with `import` blocks (`imports.tf`): the ACM
certificate and its validation record, the bucket (ACLs still enabled, as it
was made, though uploads no longer set a public ACL), its encryption and
policy (only the distribution may read it, through an OAC), the CloudFront
distribution, its `docs-smarter-sh-redirect` function (`redirect.js`, which
redirects the old `/en/latest/...` urls to the root), and the CNAME record. The
configuration describes them as they are, so adopting them changes nothing.
After that first apply, change them only in Terraform.

```console
make terraform-init    # once: the S3 backend (state key smarter/docs/terraform.tfstate)
make terraform-plan    # writes terraform/docs/tfplan: read it before applying
make terraform-apply   # applies exactly that plan
```

Run `terraform -chdir=terraform/docs fmt` and `validate` after editing, and
apply only a plan the user has seen: these are live resources in a shared
account and DNS zone.

### Rules for these stacks

These are what went wrong before, in this and other smarter-sh repositories.

- **Plain `terraform` must work.** `cd terraform/docs && terraform plan` with
  only `AWS_PROFILE` set must not prompt for anything. Terraform signs in as
  the profile's account; never add a required variable that only `make` can
  fill (an `aws_account_id` with no default made a bare `terraform apply`
  stop at a prompt). The account id is needed only for the state bucket's
  name, at `make terraform-init`. An account guard, if any, is an optional
  variable (`default = null`, and
  `allowed_account_ids = var.aws_account_id == null ? null : [var.aws_account_id]`).
- **Read account-wide singletons, never create them.** GitHub's OIDC
  provider (`token.actions.githubusercontent.com`, one per account), the
  `smarter.sh` hosted zone and the state bucket are shared by every
  repository's stack. A stack reads them with a `data` source. Creating one
  fails with `EntityAlreadyExists` (409) in an account that has it, and a
  stack that owns one breaks every other repository when it is destroyed.
  To hand off one that a stack already owns, switch to the `data` source and
  add a `removed { from = ... lifecycle { destroy = false } }` block; the plan
  must say "will no longer be managed by Terraform, but will not be
  destroyed".
- **Look in AWS before writing a stack.** Check with read-only `aws` calls
  whether the resources already exist, as they did here. Adopt them with
  `import` blocks and a configuration that describes them as they are, until
  the plan shows imports and no change to anything live, and no destroys.
  Compute import ids from `data` sources (e.g. a certificate's ARN from
  `data "aws_acm_certificate"`) so that no account id is written into this
  public repository.
- **Plan before you hand it over.** After any change, run `terraform plan`
  yourself with the user's profile (it only reads) and read it: a stack that
  validates can still fail at apply. Never leave a stale `tfplan` behind.
- **When the user's apply fails, fix the stack.** Don't explain why it was
  run "wrong" or offer workarounds; the stack is what must work.

See [references/canonical-sphinx-reference.md](references/canonical-sphinx-reference.md).
