---
name: smarter-sam-resource
description: Use when adding a new Smarter resource kind, or changing an existing one's manifest, broker, model, ownership, or kind registration. Explains the SAM (Smarter Application Manifest) architecture of Pydantic manifest models plus AbstractBroker, and gives the end-to-end checklist of every file a new kind touches.
---

# Smarter SAM Resources

## What a SAM resource is

Every Smarter resource is declared by a YAML manifest:

```yaml
apiVersion: smarter.sh/v1
kind: CustomDomain
metadata:
  name: example_com
  description: An example custom domain.
  version: 1.0.0
  tags: [example]
spec:
  config:
    domainName: example.com
status: {} # read-only, filled in by describe
```

Users `apply`, `get`, `describe`, `delete`, `deploy`, `undeploy`, and `logs` it
with the `smarter` CLI, which POSTs to `/api/v1/cli/<command>/<kind>/`. Four
layers do the work:

1. **Pydantic manifest models** validate the YAML: `metadata.py`, `spec.py`,
   `status.py`, and `model.py` (the `AbstractSAMBase` subclass), plus `const.py`
   with `MANIFEST_KIND`.
2. **A broker** (an `AbstractBroker` subclass) maps the manifest to and from the
   Django model, and implements each CLI verb. Unsupported verbs raise
   `SAMBrokerNotImplementedError`.
3. **A Django model**, owned by a user: `MetaDataWithOwnershipModel`, with
   a named `models.UniqueConstraint` on `user_profile` and `name`
   (`"<app_label>_<model_name>_unique"`; never `unique_together`). Ownership is what makes a
   resource "mine", "shared with my account", or invisible. Every resource has
   it. Don't invent a different ownership scheme.
4. **The web console**: a list page and a manifest detail page (Django views
   here, React in smarter-sh/smarter-console), and list, clone, rename, and
   delete APIs.

Every SAM resource is treated the same way. If a new kind lacks something the
others have (an owner, a kind, a manifest, a broker, a list page), that's a
design flaw to fix, not a special case.

## Reference implementations

Copy the newest, most complete examples:

- `smarter/smarter/apps/backoffice/guardrail/`: a whole app built around one kind.
- `smarter/smarter/apps/frontoffice/llmclient/` **CustomDomain**: a second kind added to an
  existing app, with verification status driven by a Celery task.
- `smarter/smarter/apps/core/secret/`: a small, simple kind.

## Checklist for a new kind

Read [references/canonical-sam-reference.md](references/canonical-sam-reference.md)
for the full file-by-file list, with the CustomDomain file for each step. In
summary:

1. **Kind registration**, in [smarter-types](https://github.com/smarter-sh/smarter-types)
   (`../smarter-types`), the package that the platform and the Python SDK
   share. `SAMKinds` is the single definition of which kinds exist:

   - add the member to `SAMKinds` in `src/smarter_types/kinds/sam_kinds.py`, and
     its row in the other modules of that folder, e.g. its place in `apply_order.py`,
   - add the thing to `SmarterJournalThings` in `src/smarter_types/journal.py`
     as `SAMKinds.<NAME>.value`, and its `choices()` entry,
   - release smarter-types, then raise its version in the platform's
     `requirements/in/base.in` and the SDK's `pyproject.toml`.

   Then, in the platform: an `apps/core/journal` migration for the changed choices,
   the kind's icon in `SAM_KIND_ICONS` in
   `smarter/smarter/apps/core/platform/sam/kinds.py`, and the kind's `const.py`,
   `MANIFEST_KIND = SAMKinds.<NAME>.value`.

2. **Manifest models**: `<app>/manifest/models/<kind>/{const,metadata,spec,status,model}.py`.
3. **Broker**: `<app>/manifest/brokers/<kind>.py`, registered in its app's
   `AppConfig.sam_brokers` (`{SAMKinds.<NAME>.value: "<dotted path of the broker class>"}`), which
   `smarter.apps.core.platform.sam.registry` reads; a kind that no app registers fails the
   system check `smarter.E001`. Every registered kind whose model is a `MetaDataWithOwnershipModel`
   is in the user broker's dependencies (`identity.manifest.brokers.owned.owned_models()`), so that
   deleting a user accounts for it. Its `get()` passes its queryset
   through `self.filter_by_annotation_selector(queryset, kwargs)`, before it
   slices it, so that `?annotation=` works for the kind
   (`test_every_kind_applies_the_selector` checks every kind). Annotations are
   a map of strings (`MetaDataModel.annotations`, rows of
   `smarter.apps.core.annotation.models.Annotation`): pass the model's map to the
   metadata model as is, with no list handling.
4. **Model and migration**: a `MetaDataWithOwnershipModel` subclass, plus a
   migration (see `smarter-migrations`).
5. **Serializer**: a `MetaDataWithOwnershipModelSerializer` subclass with
   `Meta.kind`, which `can_delete` uses to find the broker class and ask its
   `has_dependents()`, and a `manifest_url`.
6. **Views and URLs**: `views/detailview.py`, `views/listview/view.py` and
   `views/listview/api.py`, and `urls.py` with a `<App>ReverseNames` class.
7. **List page**: the page view (a `ConsoleAppView` subclass), the list api and
   the sidebar link here, then a list package and a `LIST_PAGES` entry in
   smarter-console. See `smarter-django-react`.
8. **Docs pages**: nothing to add. The console's `/docs/manifest/<kind>/` and
   `/docs/json-schema/<kind>/` cover every kind in `SAMKinds`, from the broker's
   `example_manifest()` and `schema()` through the cli api.
9. **Example manifests** (if any): once the kind is released and its JSON
   Schema published, add a folder for it to
   [smarter-sh/example-manifests](https://github.com/smarter-sh/example-manifests)
   with a pull request there (its pre-commit hooks validate each manifest). No
   app `data/` folder and no command: `initialize_platform` applies that
   repository with `load_from_github`, in `SAMKinds.apply_order()`, so give the
   kind its place there. See `smarter-management-commands`.
10. **Dashboard counts** (if the dashboard shows them):
    `smarter/smarter/apps/backoffice/console/dashboard/views/my_resources.py`.
11. **Sphinx page**: `docs/source/smarter-resources/smarter-<kind>.rst`, plus the
    toctree of its app's group (`docs/source/smarter-frontoffice.rst`, `smarter-backoffice.rst` or
    `smarter-core.rst`), the tables in `docs/source/smarter-resources.rst` and the autodoc pages. See
    `smarter-sphinx-docs`.
12. **Tests**: a broker test, view tests via `ResourceViewsTestMixin`, model and
    serializer tests, and a `tests/data/<kind>.yaml` manifest. See
    `smarter-python-testing`.
13. **Api contract**: `make api-contract`, which adds `sam/<Kind>.schema.json`
    and `sam/<Kind>.example.json` and updates `openapi.json`. Commit them. The
    same applies whenever an existing kind's manifest model or example changes.
    See `smarter-api-contract`.

## Field descriptions

The docstring of each manifest model, and the `description` of each field, are
published in the kind's JSON Schema, and from there in the SDKs, the VS Code
extension and the documentation. Write them for the author of a manifest:

- Say what the value is, or what it does, in a full sentence: "The city of the
  organization's address.", not "The city for the Account."
- Leave out the field's path, its type, and whether it is required. The schema
  already gives them.
- A model's docstring says what the section holds: "The credential, and the date
  on which it expires.", never the name of the class ("Smarter API Secret
  Manifest - Spec class.").
- Give the default, the unit, and the condition when there is one: "Defaults to
  30.", "in tokens", "Only with the regex strategy."
- A credential field is "The name of the Secret that holds ...".
- Write an example in the shape that the field's type accepts.
- End a status field with "Read only."

`test_descriptions_say_what_the_field_is` (in the contract's `test_sam.py`)
fails on a missing description, a path, or a class name.

## Broker conventions

- Logging: `logger = logging.getSmarterLogger(__name__, any_switches=[<app switch>, SmarterWaffleSwitches.MANIFEST_LOGGING])`.
- Responses are `SmarterJournaledJsonResponse`, so every CLI call is journaled.
- `apply` creates or updates inside `transaction.atomic()`. It's idempotent:
  applying the same manifest twice changes nothing.
- `describe` returns a manifest that round-trips. Its output can be applied
  again.
- `delete` calls `self.verify_no_dependencies(command)` first, which raises
  `SAMBrokerDependenciesError` while other resources depend on the object.
  Implement both halves of the dependency list, as `SAMGuardrailBroker` does:
  the classmethod `dependents(instance)`, which returns `(kind, QuerySet)` pairs
  of the rows that refer to an ORM instance and builds no brokers, and a
  `@memoized_dependencies` `dependencies()` that is just
  `return self.dependency_brokers_for(self.<instance>)`. A list page's
  `canDelete` calls `has_dependents()` for every row, which runs `EXISTS` on the
  pairs. Never build a broker per row to answer it: that cost the Guardrail list
  about 70 ms and 15 queries a row. A kind that nothing refers to returns `[]`
  from both. Call `self.cache_invalidations()` before changing or deleting the
  object.
- Errors are the broker's own `SAM<Kind>BrokerError`, raised `from` the
  original exception, with `thing=self.kind` and `command=command`.
- Side effects with infrastructure (DNS, certificates, Kubernetes) happen in
  `deploy` or in a Celery task, never in `apply`. See
  `smarter-infrastructure-safety`.
- Send `broker_ready` when the broker is constructed, as the other brokers do.
