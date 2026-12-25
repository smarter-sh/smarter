# Canonical SAM Reference: every file a new kind touches

The **CustomDomain** kind (llmclient app, release 0.18) was the most recent kind
added end to end. Use its file for each step as the model. **Guardrail** is the
model for a kind that has its own app. Paths are relative to `smarter/smarter/`
unless they start with `docs/`.

## 1. Kind registration

| Step              | File                                                                | CustomDomain example                                                                    |
| ----------------- | ------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| Journal thing     | smarter-types `src/smarter_types/journal.py`                        | `SmarterJournalThings.CUSTOM_DOMAIN = SAMKinds.CUSTOM_DOMAIN.value` and its `choices()` |
| Journal migration | `apps/core/journal/migrations/`                                     | `0007_alter_samjournal_thing_custom_domain.py`                                          |
| SAM kind          | smarter-types `src/smarter_types/kinds.py`                          | `SAMKinds.CUSTOM_DOMAIN = "CustomDomain"`, with its place in `apply_order()`            |
| Kind constant     | `apps/frontoffice/llmclient/manifest/models/custom_domain/const.py` | `MANIFEST_KIND = SAMKinds.CUSTOM_DOMAIN.value`                                          |

## 2. Manifest (Pydantic)

`apps/frontoffice/llmclient/manifest/models/custom_domain/`:

- `metadata.py`: `SAMCustomDomainMetadata`, the common metadata (name,
  description, version, tags, annotations).
- `spec.py`: `SAMCustomDomainSpec` with a nested `SAMCustomDomainSpecConfig`.
  Field validators reject bad input, such as an invalid domain name.
- `status.py`: `SAMCustomDomainStatus`, read-only, used by `describe`.
- `model.py`: `SAMCustomDomain(AbstractSAMBase)`, which ties them together.

## 3. Broker

| Step         | File                                                                                                    |
| ------------ | ------------------------------------------------------------------------------------------------------- |
| Broker       | `apps/frontoffice/llmclient/manifest/brokers/custom_domain.py`: `SAMCustomDomainBroker(AbstractBroker)` |
| Registration | `apps/<group>/<app>/apps.py`: `sam_brokers = {SAMKinds.<NAME>.value: "<dotted path of the broker>"}`    |

## 4. Django model and serializer

| Step          | File                                                                                                                                                                              |
| ------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Model         | `apps/frontoffice/llmclient/models/llmclient_custom_domain.py`: `LLMClientCustomDomain(MetaDataWithOwnershipModel)`, with a `UniqueConstraint` on `user_profile` and `name`       |
| Status fields | `verification_status` (`VerificationStatusChoices`: not verified, verifying, verified, failed), the verification date, and `set_verification_status()`                            |
| Migration     | `apps/frontoffice/llmclient/migrations/0006_llmclientcustomdomain_ownership.py`: added ownership to a released app, so it's a new migration with a data migration for legacy rows |
| Serializer    | `apps/frontoffice/llmclient/serializers.py`: `LLMClientCustomDomainListSerializer`, a `MetaDataWithOwnershipModelSerializer` with `Meta.kind`                                     |

## 5. Web console

| Step                               | File                                                                                                                       |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Detail view (manifest editor page) | `apps/frontoffice/llmclient/views/detailview.py`                                                                           |
| List page view                     | `apps/frontoffice/llmclient/views/listview/view.py` (`CustomDomainListView(ConsoleAppView)`)                               |
| List, clone, rename, delete api    | `apps/frontoffice/llmclient/views/listview/api.py`                                                                         |
| URL names                          | `apps/frontoffice/llmclient/urls.py`: `LLMClientReverseNames.custom_domain_*`                                              |
| React package                      | smarter-console's `packages/smarter-custom-domain-list/` (import-only: `src/index.ts`)                                     |
| Console route                      | smarter-console's `packages/smarter-console/src/lib/lists.ts` (`LIST_PAGES`)                                               |
| Sidebar                            | `apps/backoffice/console/context_processors.py` (`sidebar_context()`), `ConsoleSidebar` and the console's `lib/sidebar.ts` |
| Dashboard count                    | `apps/backoffice/console/dashboard/views/my_resources.py`: `get_custom_domains()`                                          |

## 6. Docs pages (nothing to add)

The console's docs pages list every kind in `SAMKinds` (the session's `samKinds`), and read a kind's example manifest
and JSON Schema from the cli api, through its broker. `apps/core/docs/urls.py` has one route for every kind's pages,
`manifest/<str:kind>/` and `json-schema/<str:kind>/`, so a new kind needs no docs view or route.

## 7. Example manifests

| Step           | File                                                                                                                         |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Manifest       | `smarter/custom-domains/example-com.yaml` in [smarter-sh/example-manifests](https://github.com/smarter-sh/example-manifests) |
| Apply order    | smarter-types `src/smarter_types/kinds.py`: `SAMKinds.apply_order()`                                                         |
| Platform setup | `apps/frontoffice/platform_admin/management/commands/initialize_platform.py`: `call_command("load_from_github", url=...)`    |

## 8. Sphinx

| Step                               | File                                                      |
| ---------------------------------- | --------------------------------------------------------- |
| Resource page                      | `docs/source/smarter-resources/smarter-custom-domain.rst` |
| Toctree of the app's group         | `docs/source/smarter-core.rst`                            |
| Tables of kinds and overview prose | `docs/source/smarter-resources.rst`                       |

## 9. Tests

| Step              | File                                                                                                            |
| ----------------- | --------------------------------------------------------------------------------------------------------------- |
| Broker            | `apps/frontoffice/llmclient/manifest/brokers/tests/test_custom_domain_broker.py` plus `data/custom_domain.yaml` |
| Views             | `apps/frontoffice/llmclient/tests/test_custom_domain_views.py`                                                  |
| Verification task | `apps/frontoffice/llmclient/tests/test_verify_custom_domain.py`                                                 |
| Example loader    | `apps/frontoffice/platform_admin/management/tests/test_load_from_github.py`                                     |
| React             | smarter-console's `packages/smarter-custom-domain-list/src/**/*.test.tsx` and stories                           |
