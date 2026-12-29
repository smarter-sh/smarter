# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



## [1.15.3](https://github.com/smarter-sh/smarter/compare/v1.15.2...v1.15.3) (2026-12-29)

### Bug Fixes

* **llmtool:** retry an extension download when the connection fails ([e305d52](https://github.com/smarter-sh/smarter/commit/e305d5276e9f6ee999b8c99a81efca823470935b))

## [1.15.2](https://github.com/smarter-sh/smarter/compare/v1.15.1...v1.15.2) (2026-12-29)

### Bug Fixes

* **api:** remove two endpoints that accept no method ([d0a7735](https://github.com/smarter-sh/smarter/commit/d0a773509a12fd950ae9373d5ef5eb2f2bc65a3f)), closes [#1361](https://github.com/smarter-sh/smarter/issues/1361)
* **llmclient:** accept only the attached API key, and fix its brokers ([4895d23](https://github.com/smarter-sh/smarter/commit/4895d23828ac45810f8e0975c86e1b8d1663a887))
* **mcpclient:** keep urls and resource URIs out of the log ([8b2faef](https://github.com/smarter-sh/smarter/commit/8b2faef4c1e4e6e03bf503b9d366df092faf75c4))
* **mcpserver:** keep tool arguments and response data out of the log ([4beb618](https://github.com/smarter-sh/smarter/commit/4beb6181f18d143452baad16c155f9689693a113))
* **orchestrator:** create nothing when the first apply fails ([b138301](https://github.com/smarter-sh/smarter/commit/b1383014b77406925d467e5a3251ed1d055fc9e8))
* **orchestrator:** validate REST changes, and build a real manifest ([6517865](https://github.com/smarter-sh/smarter/commit/65178653e262e4db01a5d3e0ed8c4b57eb55c96b))
* **platform-admin:** fail initialize_account when an account fails ([b77a89a](https://github.com/smarter-sh/smarter/commit/b77a89a549560243b990aa89c1f1fd6f6b4a3b6b))
* **platform:** serve the REST API on its own domain ([89fd03d](https://github.com/smarter-sh/smarter/commit/89fd03dc74b0c8a3e3726850ffedc7c3c29468f4))
* **prompt:** keep chats out of the log, and fix two admin pages ([8f12840](https://github.com/smarter-sh/smarter/commit/8f12840b446cc95c54560c2b4e5cd5a25ee8d2b3))
* **settings:** match local api hosts of any length in CORS ([8c43af9](https://github.com/smarter-sh/smarter/commit/8c43af9e60536aab9dc0821ef7eda3395b480406))
* **vectorsearch:** refuse to delete one in use, validate REST writes ([4e0d268](https://github.com/smarter-sh/smarter/commit/4e0d268400d20d0e118f79f95ba13f959e37570f))
* **vectorsearch:** search with the auth_secret of the Vectorsearch ([3c0c4ba](https://github.com/smarter-sh/smarter/commit/3c0c4bae46215596bd3f5392a0a2d614b18db5e6))
* **vectorsearch:** use its own log switch, complete the docstrings ([f15dc13](https://github.com/smarter-sh/smarter/commit/f15dc13ad833b71e8543a9030a95375c04b3b098))
* **vectorstore:** keep a deleted document until its chunks are gone ([e155867](https://github.com/smarter-sh/smarter/commit/e1558673dd284ed190f33d1dbf75e070f41979ef))

### Refactoring

* **llmtool:** remove the old import path of the Extension api ([ddda824](https://github.com/smarter-sh/smarter/commit/ddda82460981b7854aebb7791e8df7296460fcdd))
* **proxy:** split services into a package, document the app ([6203f10](https://github.com/smarter-sh/smarter/commit/6203f102f636abd9d4198d228041d8e5fe6d5ea8))

## [1.15.1](https://github.com/smarter-sh/smarter/compare/v1.15.0...v1.15.1) (2026-12-28)

### Bug Fixes

* **account:** keep request bodies out of the debug log ([38a61a8](https://github.com/smarter-sh/smarter/commit/38a61a86f75a4a7b71b10bd72ee4b0a286f7f3c6))
* **api:** keep conversations out of the cli prompt log and errors ([45e6c28](https://github.com/smarter-sh/smarter/commit/45e6c280c2741cf08f729875bcf8068d7bf209ae))
* **connection:** use the engine's default port when none is set ([5e38269](https://github.com/smarter-sh/smarter/commit/5e38269486d24719f53bb281aba6450d99eb11a6))
* **guardrail:** keep prompts and judge replies out of the log ([78622b9](https://github.com/smarter-sh/smarter/commit/78622b9390e16eb2d565120688d0df25db89aa11))
* **harness:** show the real request url and remove dead validation ([10dfabf](https://github.com/smarter-sh/smarter/commit/10dfabfe4024deb6d3bd140afd55860c2b12e1a3))
* **lib:** keep secrets and personal data out of the validators log ([b9c0958](https://github.com/smarter-sh/smarter/commit/b9c0958aa36708e35094f2c2947edd0797c90f2e))
* **llmtool:** keep prompts, queries and tool results out of the log ([b5740df](https://github.com/smarter-sh/smarter/commit/b5740dfb66a3fa8adef109d7a6f28f8526979f9f))
* **logging:** mask session keys and the Redis password in the log ([9e94509](https://github.com/smarter-sh/smarter/commit/9e94509df9869f0622d0abd49e232aac3e3195b7))
* **manifest:** rewrite the descriptions of the SAM models ([3e782e2](https://github.com/smarter-sh/smarter/commit/3e782e22d560cc6a56a3e4e980445cf4100b8f72))
* **provider:** verify and activate a Provider when it is applied ([6f06f41](https://github.com/smarter-sh/smarter/commit/6f06f417527a05a3f7c8d8caf051e5a6a725d244))

### Refactoring

* **core:** stop naming the models of higher apps in strings ([bed3266](https://github.com/smarter-sh/smarter/commit/bed32667e10431da2eb86f25ef8d6f08f73e9f07)), closes [#1357](https://github.com/smarter-sh/smarter/issues/1357)
* **provider:** split the models module into a package ([82da71f](https://github.com/smarter-sh/smarter/commit/82da71fb255b81ce0cdee24abb15d23130572b38))

## [1.15.0](https://github.com/smarter-sh/smarter/compare/v1.14.1...v1.15.0) (2026-12-27)

### Features

* **plugin:** add the kinds StaticPlugin and AuthToken ([d759806](https://github.com/smarter-sh/smarter/commit/d759806c7dc8a3af6d7bd99eba617c7fe3e402e7))

### Bug Fixes

* **account:** refuse an inactive subscription with a clear message ([a859401](https://github.com/smarter-sh/smarter/commit/a859401b741005d7c71bc5cb7ec13d13887c8f7c))
* **console:** install web console 1.17.4 ([c332227](https://github.com/smarter-sh/smarter/commit/c3322277580812a9c92b234da690e3905700007f))
* **infrastructure:** record deletions and honor passed credentials ([385d65e](https://github.com/smarter-sh/smarter/commit/385d65e66eaa3593f8e260af460e6f6304b82a1f))
* **journal:** report a lost entry instead of failing the request ([b5a8863](https://github.com/smarter-sh/smarter/commit/b5a886335ad6816dd889f3dbc10de7c1f1e87852))
* **platform:** remove dead code and send token signals once ([7e687e3](https://github.com/smarter-sh/smarter/commit/7e687e368824e4e7ddefd6358dda0f47cf40cee8))
* **plugin:** remove the llm directive and report deleted secrets ([c60f2da](https://github.com/smarter-sh/smarter/commit/c60f2dac4b07eec919c5d5370210e92ce4a729ef))
* **secret:** repair secret, user and account manifests and caches ([9f6782c](https://github.com/smarter-sh/smarter/commit/9f6782c1fd869edb0b63d67a954facfcd40f6d65))
* **security:** refuse probes for wp-config and Vite files ([3954b1d](https://github.com/smarter-sh/smarter/commit/3954b1d3137223f0963a45fd2af255c3fe8178c9)), closes [#1345](https://github.com/smarter-sh/smarter/issues/1345)

## [1.14.1](https://github.com/smarter-sh/smarter/compare/v1.14.0...v1.14.1) (2026-12-27)

### Bug Fixes

* **account:** keep a deactivated user from reactivating themselves ([f45d672](https://github.com/smarter-sh/smarter/commit/f45d67216f60ab9485fad3a8c1a51a8ce7e2bced))
* **account:** refuse to delete resources in use from the console ([0c3f7a2](https://github.com/smarter-sh/smarter/commit/0c3f7a214b622da8cde8a1e1834bbd7589816cf9))
* **api:** regenerate openapi.json for App Builder's permission rules ([6980b7a](https://github.com/smarter-sh/smarter/commit/6980b7a1e03d763f295abd5b56a02a086b2950a8))
* **common:** mask short secrets entirely ([874bbc6](https://github.com/smarter-sh/smarter/commit/874bbc6c71ee8123935d19fb64c863c7985ff288))
* **console:** install web console 1.17.3 ([169eeeb](https://github.com/smarter-sh/smarter/commit/169eeeb284d2909b000c1ba7707f14b81ab71480))
* **csrf:** trust an LLMClient's origin for its own request only ([c5a0c50](https://github.com/smarter-sh/smarter/commit/c5a0c50e191acfef98e6203be1e096f2f5b0af2c))
* **customdomain:** exit with an error when a command fails ([6161ff9](https://github.com/smarter-sh/smarter/commit/6161ff9e9d638657c20a2aff04490ea63b5d70cd))
* **customdomain:** keep the certificate issuer that a clone uses ([b36a019](https://github.com/smarter-sh/smarter/commit/b36a0196a1ea93a720788ac4e40328eb1e745908))
* **docs:** stop the docs build at the first page that crashes ([b5c3a29](https://github.com/smarter-sh/smarter/commit/b5c3a297554cb3094fce8b303f494d1d9f48abbf))
* **drf:** do not list other API keys in the debug log ([7400881](https://github.com/smarter-sh/smarter/commit/7400881762c6273ad50003bd25f84017e9b71346))
* **drf:** keep API keys private, and return a cloned key's token ([8d7732d](https://github.com/smarter-sh/smarter/commit/8d7732d2cd789b99a4f0e727b2469a0c97b90d8a))
* **drf:** keep the stack trace out of apply error messages ([3720bdf](https://github.com/smarter-sh/smarter/commit/3720bdf07e6138d2b844181e8b10b10e83b0b8d3))
* **drf:** remove unusable fields from the API key admin page ([7c3c98b](https://github.com/smarter-sh/smarter/commit/7c3c98b9f0e98a745cdd87152e70081b50d24df0))
* **drf:** show the token of an API key created by manifest once ([4fb3693](https://github.com/smarter-sh/smarter/commit/4fb3693b9f4c16bf6d4ec6b2a5b76e488be0b09c))
* **infrastructure:** keep the AWS account id out of the log ([5e2819e](https://github.com/smarter-sh/smarter/commit/5e2819eed099c47e3ed7bbff6a97c834367150d1))
* **journal:** return entries of any thing from the REST API ([86740a0](https://github.com/smarter-sh/smarter/commit/86740a0af7eee2bf01193d8d68ea4dc5dbf39fd9))
* **llmclient:** attach only the account's own custom domains ([4e65a0c](https://github.com/smarter-sh/smarter/commit/4e65a0c9f06848d53c530c93c654084c63c0683d))
* **logging:** keep usernames out of the log ([22e5419](https://github.com/smarter-sh/smarter/commit/22e541932eb04574ab9f4a3015597cb426f1cba0))
* **manifest:** do not quote a manifest in YAML error messages ([4729098](https://github.com/smarter-sh/smarter/commit/472909843b7186f702435ed9d59a1dabcc176eb8))
* **platform:** link account emails to the platform's own host ([4af7f47](https://github.com/smarter-sh/smarter/commit/4af7f47d818cbcf85e86a528b7d88812f055ac34))
* **repo:** use what SAMKinds knows, and unblock an edited CLAUDE.md ([33eb758](https://github.com/smarter-sh/smarter/commit/33eb7589133079e849ae5091b75b504e191ffa54))
* **secret:** keep the credential when its masked text is applied ([c2150ad](https://github.com/smarter-sh/smarter/commit/c2150ada65f5efbcf63037b159a9a0e5747c2347))
* **secret:** let the admin add and change the value of a Secret ([4e5174b](https://github.com/smarter-sh/smarter/commit/4e5174b118cd9d879502c5d24e0ea7da7e9da942))
* **secret:** tie the admin page of a secret to its own user ([61e1fec](https://github.com/smarter-sh/smarter/commit/61e1fec9a1b95465943ce04ad7507e19d6117cca))
* **settings:** skip the container diagnostics when not on Linux ([608d6bd](https://github.com/smarter-sh/smarter/commit/608d6bd603e4a376441e63c26602a005a8434239))

### Refactoring

* **account:** split three model modules into packages ([7da06f6](https://github.com/smarter-sh/smarter/commit/7da06f6ba5a27a1b379f5da2d9ed6e5e20a0634c))
* **manifest:** split the abstract broker into a package ([9f67397](https://github.com/smarter-sh/smarter/commit/9f67397835377bbcb7856b73a77fe992f82f763a))
* **platform:** remove the unused get_user_from_request ([b62dddd](https://github.com/smarter-sh/smarter/commit/b62dddd0e8b71eb4c6eb987f09b1eda9e3fa724c))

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
