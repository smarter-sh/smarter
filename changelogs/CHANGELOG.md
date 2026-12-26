# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



## [1.14.0](https://github.com/smarter-sh/smarter/compare/v1.13.0...v1.14.0) (2026-12-26)

### ⚠ BREAKING CHANGES

* existing resources become private on upgrade, except Proxies and the Smarter account's resources. Owners must add sharing: shared under spec, and apply the manifest again, for each resource that colleagues use, including Secrets, Connections and Plugins that colleagues' resources depend on. Add the same line to the manifest of any shared Proxy before applying it again, or it becomes private and colleagues' API keys stop working with it.

* Alpha - App Builder's public API and live updates, the harness as its own app ([#1343](https://github.com/smarter-sh/smarter/issues/1343)) ([f8f79a9](https://github.com/smarter-sh/smarter/commit/f8f79a9f11cbc4a6d3d3d170c54b33edfbbd4676)), closes [#1322](https://github.com/smarter-sh/smarter/issues/1322) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1329](https://github.com/smarter-sh/smarter/issues/1329) [#1328](https://github.com/smarter-sh/smarter/issues/1328) [#1327](https://github.com/smarter-sh/smarter/issues/1327) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1118](https://github.com/smarter-sh/smarter/issues/1118) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1333](https://github.com/smarter-sh/smarter/issues/1333) [#1331](https://github.com/smarter-sh/smarter/issues/1331) [#1337](https://github.com/smarter-sh/smarter/issues/1337) [#1336](https://github.com/smarter-sh/smarter/issues/1336) [#1339](https://github.com/smarter-sh/smarter/issues/1339) [#1339](https://github.com/smarter-sh/smarter/issues/1339) [#1340](https://github.com/smarter-sh/smarter/issues/1340) [#1319](https://github.com/smarter-sh/smarter/issues/1319) [#1321](https://github.com/smarter-sh/smarter/issues/1321) [#1322](https://github.com/smarter-sh/smarter/issues/1322) [#1085](https://github.com/smarter-sh/smarter/issues/1085) [#1320](https://github.com/smarter-sh/smarter/issues/1320) [#1341](https://github.com/smarter-sh/smarter/issues/1341) [#1342](https://github.com/smarter-sh/smarter/issues/1342) [#1342](https://github.com/smarter-sh/smarter/issues/1342)

## [1.13.0](https://github.com/smarter-sh/smarter/compare/v1.12.0...v1.13.0) (2026-12-25)

### ⚠ BREAKING CHANGES

* existing resources become private on upgrade, except Proxies and the Smarter account's resources. Owners must add sharing: shared under spec, and apply the manifest again, for each resource that colleagues use, including Secrets, Connections and Plugins that colleagues' resources depend on. Add the same line to the manifest of any shared Proxy before applying it again, or it becomes private and colleagues' API keys stop working with it.

* Alpha - App Builder, Databases and FileStores, chat attachments, docs by app group ([#1338](https://github.com/smarter-sh/smarter/issues/1338)) ([71dc52d](https://github.com/smarter-sh/smarter/commit/71dc52d5b8ba7aeb392f8933610870d2e1cfd2c9)), closes [#1322](https://github.com/smarter-sh/smarter/issues/1322) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1329](https://github.com/smarter-sh/smarter/issues/1329) [#1328](https://github.com/smarter-sh/smarter/issues/1328) [#1327](https://github.com/smarter-sh/smarter/issues/1327) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1118](https://github.com/smarter-sh/smarter/issues/1118) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1333](https://github.com/smarter-sh/smarter/issues/1333) [#1331](https://github.com/smarter-sh/smarter/issues/1331) [#1337](https://github.com/smarter-sh/smarter/issues/1337) [#1336](https://github.com/smarter-sh/smarter/issues/1336)

## [1.12.0](https://github.com/smarter-sh/smarter/compare/v1.11.4...v1.12.0) (2026-12-24)

### ⚠ BREAKING CHANGES

* existing resources become private on upgrade, except Proxies and the Smarter account's resources. Owners must add sharing: shared under spec, and apply the manifest again, for each resource that colleagues use, including Secrets, Connections and Plugins that colleagues' resources depend on. Add the same line to the manifest of any shared Proxy before applying it again, or it becomes private and colleagues' API keys stop working with it.
* existing resources become private on upgrade, except Proxies and the Smarter account's resources. Owners must add sharing: shared under spec, and apply the manifest again, for each resource that colleagues use, including Secrets, Connections and Plugins that colleagues' resources depend on. Add the same line to the manifest of any shared Proxy before applying it again, or it becomes private and colleagues' API keys stop working with it.

* Alpha - fix(ci): release 1.12.0, stackademy's new layout in the docs ([#1334](https://github.com/smarter-sh/smarter/issues/1334)) ([3fc1da8](https://github.com/smarter-sh/smarter/commit/3fc1da890b7ba2aee86be2f14d66ae731d87c5a5)), closes [#1322](https://github.com/smarter-sh/smarter/issues/1322) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1329](https://github.com/smarter-sh/smarter/issues/1329) [#1328](https://github.com/smarter-sh/smarter/issues/1328) [#1327](https://github.com/smarter-sh/smarter/issues/1327) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1118](https://github.com/smarter-sh/smarter/issues/1118) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1333](https://github.com/smarter-sh/smarter/issues/1333) [#1331](https://github.com/smarter-sh/smarter/issues/1331)
* Alpha - Interviews, Catalogs, approvals, actions, agents, one harness with Anthropic ([#1331](https://github.com/smarter-sh/smarter/issues/1331)) ([5945f69](https://github.com/smarter-sh/smarter/commit/5945f69640a2830ef57f93f34971f6c96b875d62)), closes [#1322](https://github.com/smarter-sh/smarter/issues/1322) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1325](https://github.com/smarter-sh/smarter/issues/1325) [#1329](https://github.com/smarter-sh/smarter/issues/1329) [#1328](https://github.com/smarter-sh/smarter/issues/1328) [#1327](https://github.com/smarter-sh/smarter/issues/1327) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1118](https://github.com/smarter-sh/smarter/issues/1118) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1330](https://github.com/smarter-sh/smarter/issues/1330) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1323](https://github.com/smarter-sh/smarter/issues/1323) [#1333](https://github.com/smarter-sh/smarter/issues/1333)

## [1.11.4](https://github.com/smarter-sh/smarter/compare/v1.11.3...v1.11.4) (2026-12-19)

### Bug Fixes

* **doodle:** ask Wikidata for an edition's top articles in batches ([955862a](https://github.com/smarter-sh/smarter/commit/955862a5a7549efddd2019d773b4aab42d83b4e5)), closes [#1316](https://github.com/smarter-sh/smarter/issues/1316)
* **llmclient:** deploy a new, deployed LLMClient after it is saved, with its id ([7293173](https://github.com/smarter-sh/smarter/commit/72931737b4e6302ba65485af9a3992fdce65881b)), closes [#1167](https://github.com/smarter-sh/smarter/issues/1167)
* **security:** recognize .env copies, .old/.save/.orig backups, .composer and node_modules as sensitive paths ([79c05fd](https://github.com/smarter-sh/smarter/commit/79c05fdc5a345bba3fe2d195de5afaf968af2f80)), closes [#1314](https://github.com/smarter-sh/smarter/issues/1314)

## [1.11.3](https://github.com/smarter-sh/smarter/compare/v1.11.2...v1.11.3) (2026-12-18)

### Bug Fixes

* **commitlint:** update only its own pull request comment ([60a599e](https://github.com/smarter-sh/smarter/commit/60a599e34fcdece60a77a2170816c7faaa76b54c))

## [1.11.2](https://github.com/smarter-sh/smarter/compare/v1.11.1...v1.11.2) (2026-12-18)

### Bug Fixes

* **commitlint:** use supported validation options ([977b528](https://github.com/smarter-sh/smarter/commit/977b5285a3cda5e507ee96c0fc5084d3fec92043))

## [1.11.1](https://github.com/smarter-sh/smarter/compare/v1.11.0...v1.11.1) (2026-12-18)

### Bug Fixes

* **console:** install smarter-console 1.10.4, translate its messages ([94e7d99](https://github.com/smarter-sh/smarter/commit/94e7d99c44a26ba17c3582a9ba332e461450ed45)), closes [#1303](https://github.com/smarter-sh/smarter/issues/1303) [#1302](https://github.com/smarter-sh/smarter/issues/1302) [#1180](https://github.com/smarter-sh/smarter/issues/1180)
* **egress:** let a deployment enforce the egress proxy's allowlist ([361404c](https://github.com/smarter-sh/smarter/commit/361404ca8f0c8125d8cd958e890c9bdc13504875)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085)
* **extensions:** never import an extension's code in the app ([d9079cd](https://github.com/smarter-sh/smarter/commit/d9079cd1e9abf23f0000e33158b035ee7d00ec8b))
* **orchestrator:** route by meaning, and give api keys real tags ([623ecad](https://github.com/smarter-sh/smarter/commit/623ecad7faf47f02cc3238d3049f987fd618ddec)), closes [#442](https://github.com/smarter-sh/smarter/issues/442)
* **security:** block probes for dumps, archives and credential files ([762d290](https://github.com/smarter-sh/smarter/commit/762d2906bba175c073e01c861f2b3e017a018dd5)), closes [#1307](https://github.com/smarter-sh/smarter/issues/1307)
* **security:** throttle requests for hosts that smarter doesn't serve ([bba755a](https://github.com/smarter-sh/smarter/commit/bba755a28fb23e03bf5253136270a13efd23e647)), closes [#1311](https://github.com/smarter-sh/smarter/issues/1311) [#1309](https://github.com/smarter-sh/smarter/issues/1309) [#1280](https://github.com/smarter-sh/smarter/issues/1280)

## [1.11.0](https://github.com/smarter-sh/smarter/compare/v1.10.0...v1.11.0) (2026-12-18)

### Features

* **guardrail:** screen tool call arguments before the calls run ([fd9c071](https://github.com/smarter-sh/smarter/commit/fd9c071d0b9da619d1bae21d79d825c00ab23d42)), closes [#1302](https://github.com/smarter-sh/smarter/issues/1302)

### Bug Fixes

* **drf:** limit api keys and operations endpoint to allowed networks ([ffc1e81](https://github.com/smarter-sh/smarter/commit/ffc1e81376968454e2770f1317fc12d560697ee9)), closes [#1303](https://github.com/smarter-sh/smarter/issues/1303) [#1301](https://github.com/smarter-sh/smarter/issues/1301) [#1289](https://github.com/smarter-sh/smarter/issues/1289) [#1303](https://github.com/smarter-sh/smarter/issues/1303)
* **guardrail:** decode nested encodings and report them ([ed8d729](https://github.com/smarter-sh/smarter/commit/ed8d729852797a90b5da672005718c8d0a9fb64f)), closes [#1305](https://github.com/smarter-sh/smarter/issues/1305)
* **infrastructure:** send email with SES's HTTPS api, by a setting ([9e8abc0](https://github.com/smarter-sh/smarter/commit/9e8abc05911bbd744221758cdf5769ccdfdad36b)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085)
* **llmtool:** seal each tool call with its own key, claimed once ([153633c](https://github.com/smarter-sh/smarter/commit/153633cf57eaaa28b8fe6b8351195d0eee46f7ed)), closes [#1293](https://github.com/smarter-sh/smarter/issues/1293) [#1304](https://github.com/smarter-sh/smarter/issues/1304)
* **mcpclient:** add the migration for the oauth field's help text ([cdf835e](https://github.com/smarter-sh/smarter/commit/cdf835e1b3ab699bb677535af1e1bf1b7e851c1f))
* **prompt:** log a refused GET of an LLMClient's config at INFO ([66cf1a1](https://github.com/smarter-sh/smarter/commit/66cf1a1574080c0cd3efe2b3cd5908b62b5eda40)), closes [#1299](https://github.com/smarter-sh/smarter/issues/1299) [#1275](https://github.com/smarter-sh/smarter/issues/1275)
* **provider:** log a model that can't chat at WARNING, not as 3 ERRORs ([2dec5d4](https://github.com/smarter-sh/smarter/commit/2dec5d453920349f9bf2a7690529f551c7dadba2)), closes [#1299](https://github.com/smarter-sh/smarter/issues/1299)
* **provider:** log a summary of provider errors, never their text ([7e29c1d](https://github.com/smarter-sh/smarter/commit/7e29c1d143c819c24ad33ea611078833c89eb76a)), closes [#1298](https://github.com/smarter-sh/smarter/issues/1298)
* **security:** refuse requests that skip the edge WAF, read the client ([f0fd2a3](https://github.com/smarter-sh/smarter/commit/f0fd2a3d30546e96305117eb5937f12cf1791289)), closes [#1301](https://github.com/smarter-sh/smarter/issues/1301) [#1301](https://github.com/smarter-sh/smarter/issues/1301)

## [1.10.0](https://github.com/smarter-sh/smarter/compare/v1.9.0...v1.10.0) (2026-12-17)

### Features

* **guardrail:** screen MCP tool definitions, pin them as MCP Tools ([5879de8](https://github.com/smarter-sh/smarter/commit/5879de892966dc763bd004a14793a498e5942bfb))
* **mcpclient:** ask the user before running MCP tool calls ([42330e5](https://github.com/smarter-sh/smarter/commit/42330e53fc5123543aa9647e02f4720862bb5116))
* **mcpclient:** authorize oauth2 MCPClients with OAuth 2.1 and PKCE ([711644a](https://github.com/smarter-sh/smarter/commit/711644a04de4d5cba1c2cf95ef8be7e0a497f2bb)), closes [#1292](https://github.com/smarter-sh/smarter/issues/1292)

### Bug Fixes

* **infrastructure:** name traefik's per-client limits on every ingress ([c5ebcf3](https://github.com/smarter-sh/smarter/commit/c5ebcf39396e11464204dd7d8525aa131b7fa780))
* **llmtool:** encrypt tool calls and their results in Redis ([1a600e0](https://github.com/smarter-sh/smarter/commit/1a600e0325b08aafac4dd27124e969eb307f1fe2)), closes [#1293](https://github.com/smarter-sh/smarter/issues/1293) [#1293](https://github.com/smarter-sh/smarter/issues/1293)
* **mcpclient:** count all pending pins, warn on one, document pinning ([09942ea](https://github.com/smarter-sh/smarter/commit/09942ea41e7ddbc4b181e433a41d06a6d370ef59)), closes [#1290](https://github.com/smarter-sh/smarter/issues/1290)
* **mcpserver:** rate-limit by api key and user, send RateLimit headers ([b437070](https://github.com/smarter-sh/smarter/commit/b437070ccf7c34df3260be81e75143150358582e))

### Refactoring

* **provider:** take the thread's message types from smarter-types ([63c8a52](https://github.com/smarter-sh/smarter/commit/63c8a52a382a37422279343573621b60ccbd8499))

### Performance

* **guardrail:** skip unicode folding for ascii, read each text once ([2d605b9](https://github.com/smarter-sh/smarter/commit/2d605b92efacdcd697925afc151dfaec4023da20)), closes [#1291](https://github.com/smarter-sh/smarter/issues/1291)

## [1.9.0](https://github.com/smarter-sh/smarter/compare/v1.8.4...v1.9.0) (2026-12-17)

### Features

* **guardrail:** guard tool results, pin MCP tools, type chat messages ([c38c9a5](https://github.com/smarter-sh/smarter/commit/c38c9a53d0ba46272fa5c47f148d3823a790d696)), closes [#1290](https://github.com/smarter-sh/smarter/issues/1290) [#1291](https://github.com/smarter-sh/smarter/issues/1291) [#1290](https://github.com/smarter-sh/smarter/issues/1290)

## [1.8.4](https://github.com/smarter-sh/smarter/compare/v1.8.3...v1.8.4) (2026-12-16)

### Bug Fixes

* **account:** work out what a user's permission settings result in ([5658faa](https://github.com/smarter-sh/smarter/commit/5658faa08c3663f14dd963e952507a44bfbe3d97))
* **i18n:** translate console 1.10.1's messages in makemessages' format ([c903e80](https://github.com/smarter-sh/smarter/commit/c903e803b3cd8fb1e9b0e84f8491e14b56c142bb))

## [1.8.3](https://github.com/smarter-sh/smarter/compare/v1.8.2...v1.8.3) (2026-12-16)

### Bug Fixes

* **deploy:** sign helm in to Docker Hub before pulling bitnami charts ([67bd951](https://github.com/smarter-sh/smarter/commit/67bd951f72dd8e7a7eb645506ec00ea178c3f2ba))

# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).
