# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



## [1.1.0](https://github.com/smarter-sh/smarter/compare/v1.0.22...v1.1.0) (2026-12-08)

### Features

* **drf:** resource-scoped api keys, with usage, budgets and a manager ([0d147d6](https://github.com/smarter-sh/smarter/commit/0d147d65abb51bd126b1084d5e03af98e370a1fa))
* **proxy:** add usage reports by period, user and API key ([4dab85e](https://github.com/smarter-sh/smarter/commit/4dab85e3f791bd642e8fd80c7c0dcc23f7ffe55c))
* **proxy:** journal every request that a Proxy forwards ([3539e70](https://github.com/smarter-sh/smarter/commit/3539e70eb221f8612e1a79aee6c9e318356f13e9))
* **proxy:** serve a Proxy on a custom domain ([738bb8c](https://github.com/smarter-sh/smarter/commit/738bb8c22dd353195c544a0cec8a19f57cffb36f))

### Bug Fixes

* **account:** log a manifest's client error as a warning, not an error ([9fa15da](https://github.com/smarter-sh/smarter/commit/9fa15da0b23c84ac0363be9ce7e2815b8e796d78))
* **cache:** keep cached list pages for a day ([614d9e9](https://github.com/smarter-sh/smarter/commit/614d9e989eb4e94a4d8a903dfe33a7b44edb35fc))
* **connection:** read SqlConnection TLS settings as PEM, not paths ([e9a2488](https://github.com/smarter-sh/smarter/commit/e9a24883a8cd2cee9bfdd4c279b12a97de1eee1f))
* **llmclient:** log a not-ready LLMClient at debug, not as a warning ([74d0578](https://github.com/smarter-sh/smarter/commit/74d05785e0f3450dbc8669802108468c96ccb5e0))
* **llmclient:** stop a deployment when the LLMClient was undeployed ([5549cee](https://github.com/smarter-sh/smarter/commit/5549cee950cdcfbe8815fe068e657bd28f9ce9aa))

### Refactoring

* **customdomain:** own app, with a ClusterIssuer per domain ([78e36c8](https://github.com/smarter-sh/smarter/commit/78e36c8886896a5bee84c2657a096a40b0f1faac))
* **proxy:** fold the prompt passthrough into Proxy ([a8c2e61](https://github.com/smarter-sh/smarter/commit/a8c2e616c0fcb054856b2688aa65f30912114a6d))

## [1.0.22](https://github.com/smarter-sh/smarter/compare/v1.0.21...v1.0.22) (2026-12-08)

### Bug Fixes

* **llmtool:** log plugin rows' ids, not their content, in the model receivers ([6950a38](https://github.com/smarter-sh/smarter/commit/6950a38ba991f85ae9f09b753f938ee6b826c3ee)), closes [#1184](https://github.com/smarter-sh/smarter/issues/1184)
* plugin log leaks, apply 500s and the passthrough api's profile ([a283f8c](https://github.com/smarter-sh/smarter/commit/a283f8c1ead5482a03212391a9e884fd3a5707a4)), closes [#1185](https://github.com/smarter-sh/smarter/issues/1185) [#1189](https://github.com/smarter-sh/smarter/issues/1189) [#990](https://github.com/smarter-sh/smarter/issues/990) [#1143](https://github.com/smarter-sh/smarter/issues/1143) [#1184](https://github.com/smarter-sh/smarter/issues/1184) [#1186](https://github.com/smarter-sh/smarter/issues/1186) [#1187](https://github.com/smarter-sh/smarter/issues/1187) [#1188](https://github.com/smarter-sh/smarter/issues/1188) [#1190](https://github.com/smarter-sh/smarter/issues/1190)

## [1.0.22-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.22-alpha.1...v1.0.22-alpha.2) (2026-12-08)

### Bug Fixes

* **llmtool:** log plugin rows' ids, not their content, in the model receivers ([6950a38](https://github.com/smarter-sh/smarter/commit/6950a38ba991f85ae9f09b753f938ee6b826c3ee)), closes [#1184](https://github.com/smarter-sh/smarter/issues/1184)

## [1.0.22-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.21...v1.0.22-alpha.1) (2026-12-08)

### Bug Fixes

* plugin log leaks, apply 500s and the passthrough api's profile ([a283f8c](https://github.com/smarter-sh/smarter/commit/a283f8c1ead5482a03212391a9e884fd3a5707a4)), closes [#1185](https://github.com/smarter-sh/smarter/issues/1185) [#1189](https://github.com/smarter-sh/smarter/issues/1189) [#990](https://github.com/smarter-sh/smarter/issues/990) [#1143](https://github.com/smarter-sh/smarter/issues/1143) [#1184](https://github.com/smarter-sh/smarter/issues/1184) [#1186](https://github.com/smarter-sh/smarter/issues/1186) [#1187](https://github.com/smarter-sh/smarter/issues/1187) [#1188](https://github.com/smarter-sh/smarter/issues/1188) [#1190](https://github.com/smarter-sh/smarter/issues/1190)

## [1.0.21](https://github.com/smarter-sh/smarter/compare/v1.0.20...v1.0.21) (2026-12-07)

### Bug Fixes

* **infrastructure:** mask resource ids in the ledger receivers' log ([f411ddc](https://github.com/smarter-sh/smarter/commit/f411ddc2bca19c9d3bd124aeddd0519bb0ff013a))
* **llmclient:** deploy a new, deployed LLMClient once it has its id ([8df276b](https://github.com/smarter-sh/smarter/commit/8df276b7ddac126e6de91bbab15dd94fc84a61ab))
* **settings:** no waffle database logins in the backup job ([2bbaa14](https://github.com/smarter-sh/smarter/commit/2bbaa14babb4d8d8302f9ffc72df512ca47b13d5))

## [1.0.21-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.20...v1.0.21-alpha.1) (2026-12-07)

### Bug Fixes

* **infrastructure:** mask resource ids in the ledger receivers' log ([f411ddc](https://github.com/smarter-sh/smarter/commit/f411ddc2bca19c9d3bd124aeddd0519bb0ff013a))
* **llmclient:** deploy a new, deployed LLMClient once it has its id ([8df276b](https://github.com/smarter-sh/smarter/commit/8df276b7ddac126e6de91bbab15dd94fc84a61ab))
* **settings:** no waffle database logins in the backup job ([2bbaa14](https://github.com/smarter-sh/smarter/commit/2bbaa14babb4d8d8302f9ffc72df512ca47b13d5))

## [1.0.20](https://github.com/smarter-sh/smarter/compare/v1.0.19...v1.0.20) (2026-12-06)

### Bug Fixes

* **account:** add name to get Account items, so describe can find them ([f6202fc](https://github.com/smarter-sh/smarter/commit/f6202fce1d0247a17cacf61bd7988dc8c8265d7b)), closes [#1162](https://github.com/smarter-sh/smarter/issues/1162)
* **account:** validate the branding timezone, rename the admin account ([4afaeaf](https://github.com/smarter-sh/smarter/commit/4afaeafd7b0b282717af31adf23eb53051db9211)), closes [#1160](https://github.com/smarter-sh/smarter/issues/1160)
* **api:** correct mislabeled field descriptions in SAM JSON Schemas ([2ea5e4c](https://github.com/smarter-sh/smarter/commit/2ea5e4c859b8f3c84f3565e4351f4b28639033ec))
* **api:** type the logs response, with data.logs in every reply ([de9077a](https://github.com/smarter-sh/smarter/commit/de9077a9af8d24dfd2a87c1072d61b624bfcdcb6)), closes [#1161](https://github.com/smarter-sh/smarter/issues/1161) [#1164](https://github.com/smarter-sh/smarter/issues/1164)
* **llmclient:** answer 501 to logs, which LLMClients don't implement ([f359475](https://github.com/smarter-sh/smarter/commit/f359475000e3ce9ed4d8f8706c34c7bf56c8397d))
* **llmhost:** answer 503 when the cluster is down, not 500 ([dbffbf1](https://github.com/smarter-sh/smarter/commit/dbffbf18dcfd826bf80f135b4fc159f72631ab46))
* **secret:** keep encryptedValue out of get Secret's items and titles ([7d403a8](https://github.com/smarter-sh/smarter/commit/7d403a8d52c03d2ad60fd425a98a5642af351171))

## [1.0.20-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.20-alpha.1...v1.0.20-alpha.2) (2026-12-06)

### Bug Fixes

* **account:** validate the branding timezone, rename the admin account ([4afaeaf](https://github.com/smarter-sh/smarter/commit/4afaeafd7b0b282717af31adf23eb53051db9211)), closes [#1160](https://github.com/smarter-sh/smarter/issues/1160)

## [1.0.20-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.19...v1.0.20-alpha.1) (2026-12-06)

### Bug Fixes

* **account:** add name to get Account items, so describe can find them ([f6202fc](https://github.com/smarter-sh/smarter/commit/f6202fce1d0247a17cacf61bd7988dc8c8265d7b)), closes [#1162](https://github.com/smarter-sh/smarter/issues/1162)
* **api:** correct mislabeled field descriptions in SAM JSON Schemas ([2ea5e4c](https://github.com/smarter-sh/smarter/commit/2ea5e4c859b8f3c84f3565e4351f4b28639033ec))
* **api:** type the logs response, with data.logs in every reply ([de9077a](https://github.com/smarter-sh/smarter/commit/de9077a9af8d24dfd2a87c1072d61b624bfcdcb6)), closes [#1161](https://github.com/smarter-sh/smarter/issues/1161) [#1164](https://github.com/smarter-sh/smarter/issues/1164)
* **llmclient:** answer 501 to logs, which LLMClients don't implement ([f359475](https://github.com/smarter-sh/smarter/commit/f359475000e3ce9ed4d8f8706c34c7bf56c8397d))
* **llmhost:** answer 503 when the cluster is down, not 500 ([dbffbf1](https://github.com/smarter-sh/smarter/commit/dbffbf18dcfd826bf80f135b4fc159f72631ab46))
* **secret:** keep encryptedValue out of get Secret's items and titles ([7d403a8](https://github.com/smarter-sh/smarter/commit/7d403a8d52c03d2ad60fd425a98a5642af351171))

## [1.0.19](https://github.com/smarter-sh/smarter/compare/v1.0.18...v1.0.19) (2026-12-05)

### Bug Fixes

* **infrastructure:** keep six months of pod logs in loki, not 72 hours ([ed512e1](https://github.com/smarter-sh/smarter/commit/ed512e1fcfb3b1b15ea33e41146e280189ec1d2b)), closes [#1078](https://github.com/smarter-sh/smarter/issues/1078)
* **requirements:** bump filelock to 4.3.3 for 30 published advisories ([a8f7470](https://github.com/smarter-sh/smarter/commit/a8f7470d61bf9282f1e4dfbd2f280b270bffcd94))

## [1.0.19-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.19-alpha.1...v1.0.19-alpha.2) (2026-12-05)

### Bug Fixes

* **requirements:** bump filelock to 4.3.3 for 30 published advisories ([a8f7470](https://github.com/smarter-sh/smarter/commit/a8f7470d61bf9282f1e4dfbd2f280b270bffcd94))

## [1.0.19-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.18...v1.0.19-alpha.1) (2026-12-05)

### Bug Fixes

* **infrastructure:** keep six months of pod logs in loki, not 72 hours ([ed512e1](https://github.com/smarter-sh/smarter/commit/ed512e1fcfb3b1b15ea33e41146e280189ec1d2b)), closes [#1078](https://github.com/smarter-sh/smarter/issues/1078)

## [1.0.18](https://github.com/smarter-sh/smarter/compare/v1.0.17...v1.0.18) (2026-12-05)

### Bug Fixes

* **llmclient:** log a missing A record at INFO in destroy_domain_A_record ([3257d3f](https://github.com/smarter-sh/smarter/commit/3257d3fadaa33c11f47dd9ec5e991d042772d19e)), closes [#1150](https://github.com/smarter-sh/smarter/issues/1150)
* **settings:** retry AWS through the egress proxy, run two proxies ([2f84db7](https://github.com/smarter-sh/smarter/commit/2f84db7b7a69b7d6863a16408a7d22c26d6df682))

## [1.0.18-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.18-alpha.1...v1.0.18-alpha.2) (2026-12-05)

### Bug Fixes

* **settings:** retry AWS through the egress proxy, run two proxies ([2f84db7](https://github.com/smarter-sh/smarter/commit/2f84db7b7a69b7d6863a16408a7d22c26d6df682))

## [1.0.18-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.17...v1.0.18-alpha.1) (2026-12-05)

### Bug Fixes

* **llmclient:** log a missing A record at INFO in destroy_domain_A_record ([3257d3f](https://github.com/smarter-sh/smarter/commit/3257d3fadaa33c11f47dd9ec5e991d042772d19e)), closes [#1150](https://github.com/smarter-sh/smarter/issues/1150)

## [1.0.17](https://github.com/smarter-sh/smarter/compare/v1.0.16...v1.0.17) (2026-12-03)

### Bug Fixes

* **account:** never set a password from another account's Secret ([80bdda9](https://github.com/smarter-sh/smarter/commit/80bdda97916c2a3bde42859a6580c8c0edfe6ae7))
* **account:** resolve referenced resources by the sharing rule ([4a1e9b5](https://github.com/smarter-sh/smarter/commit/4a1e9b5e68b5abf442632ad9ee40f8a36c85c154))
* **api:** keep the bug report note of a 500 out of the log ([d18350a](https://github.com/smarter-sh/smarter/commit/d18350a42d507e18bd639fa73f923919bcb95325))
* **connection:** log no connection settings, exempt None in Alloy ([513f38b](https://github.com/smarter-sh/smarter/commit/513f38b95371b781b6292ace82c18bc4112337d5))

## [1.0.17-alpha.3](https://github.com/smarter-sh/smarter/compare/v1.0.17-alpha.2...v1.0.17-alpha.3) (2026-12-03)

### Bug Fixes

* **account:** never set a password from another account's Secret ([80bdda9](https://github.com/smarter-sh/smarter/commit/80bdda97916c2a3bde42859a6580c8c0edfe6ae7))

## [1.0.17-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.17-alpha.1...v1.0.17-alpha.2) (2026-12-03)

### Bug Fixes

* **account:** resolve referenced resources by the sharing rule ([4a1e9b5](https://github.com/smarter-sh/smarter/commit/4a1e9b5e68b5abf442632ad9ee40f8a36c85c154))

## [1.0.17-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.16...v1.0.17-alpha.1) (2026-12-03)

### Bug Fixes

* **api:** keep the bug report note of a 500 out of the log ([d18350a](https://github.com/smarter-sh/smarter/commit/d18350a42d507e18bd639fa73f923919bcb95325))
* **connection:** log no connection settings, exempt None in Alloy ([513f38b](https://github.com/smarter-sh/smarter/commit/513f38b95371b781b6292ace82c18bc4112337d5))

## [1.0.16](https://github.com/smarter-sh/smarter/compare/v1.0.15...v1.0.16) (2026-12-03)

### Bug Fixes

* **account:** skip a .yaml.tpl whose placeholders can't be filled in ([3309c3a](https://github.com/smarter-sh/smarter/commit/3309c3ae36bc27ac587df2d7b86e11ea5561701a)), closes [#1137](https://github.com/smarter-sh/smarter/issues/1137) [#1140](https://github.com/smarter-sh/smarter/issues/1140)
* **connection:** answer 404 and save nothing for a missing Secret ([7e2e17e](https://github.com/smarter-sh/smarter/commit/7e2e17e2084c29ab4afa1005e28dd3bef445d01f))

### Refactoring

* **provider:** split the prompt handler into a harness package ([f2b47f9](https://github.com/smarter-sh/smarter/commit/f2b47f989b237ed78b6edac7c3fda1e4e352d37b))

## [1.0.16-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.16-alpha.1...v1.0.16-alpha.2) (2026-12-03)

### Bug Fixes

* **connection:** answer 404 and save nothing for a missing Secret ([7e2e17e](https://github.com/smarter-sh/smarter/commit/7e2e17e2084c29ab4afa1005e28dd3bef445d01f))

### Refactoring

* **provider:** split the prompt handler into a harness package ([f2b47f9](https://github.com/smarter-sh/smarter/commit/f2b47f989b237ed78b6edac7c3fda1e4e352d37b))

## [1.0.16-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.15...v1.0.16-alpha.1) (2026-12-03)

### Bug Fixes

* **account:** skip a .yaml.tpl whose placeholders can't be filled in ([3309c3a](https://github.com/smarter-sh/smarter/commit/3309c3ae36bc27ac587df2d7b86e11ea5561701a)), closes [#1137](https://github.com/smarter-sh/smarter/issues/1137) [#1140](https://github.com/smarter-sh/smarter/issues/1140)

## [1.0.15](https://github.com/smarter-sh/smarter/compare/v1.0.14...v1.0.15) (2026-12-02)

### Bug Fixes

* **api:** let regular users apply and delete their own resources ([2079822](https://github.com/smarter-sh/smarter/commit/20798223750ae944d9c6ba7d88121793016d8cf4))

## [1.0.15-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.14...v1.0.15-alpha.1) (2026-12-02)

### Bug Fixes

* **api:** let regular users apply and delete their own resources ([2079822](https://github.com/smarter-sh/smarter/commit/20798223750ae944d9c6ba7d88121793016d8cf4))

## [1.0.14](https://github.com/smarter-sh/smarter/compare/v1.0.13...v1.0.14) (2026-12-02)

### Bug Fixes

* **account:** save a resource whose name another user of the account owns ([9e18e93](https://github.com/smarter-sh/smarter/commit/9e18e9350eaacd81a4c92c7add412c559961d708)), closes [#1132](https://github.com/smarter-sh/smarter/issues/1132) [#1133](https://github.com/smarter-sh/smarter/issues/1133) [#1132](https://github.com/smarter-sh/smarter/issues/1132) [#1133](https://github.com/smarter-sh/smarter/issues/1133)
* **account:** skip files that are not valid YAML in a repository apply ([ef4b5f2](https://github.com/smarter-sh/smarter/commit/ef4b5f2b3b53230de94429031eaa68b6dc1a3b46))
* **secret:** name a Secret as "Secret <name>" in every receiver's log message ([f0e0b6b](https://github.com/smarter-sh/smarter/commit/f0e0b6b428568f37145c12d37504702eb6c9b6af)), closes [#1135](https://github.com/smarter-sh/smarter/issues/1135) [#1135](https://github.com/smarter-sh/smarter/issues/1135)
* **secret:** type the model receivers' sender as the Secret class ([b43c721](https://github.com/smarter-sh/smarter/commit/b43c721724fddaa9ad66f65f0f9b273869d24e05))

## [1.0.14-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.14-alpha.1...v1.0.14-alpha.2) (2026-12-02)

### Bug Fixes

* **account:** skip files that are not valid YAML in a repository apply ([ef4b5f2](https://github.com/smarter-sh/smarter/commit/ef4b5f2b3b53230de94429031eaa68b6dc1a3b46))
* **secret:** type the model receivers' sender as the Secret class ([b43c721](https://github.com/smarter-sh/smarter/commit/b43c721724fddaa9ad66f65f0f9b273869d24e05))

## [1.0.14-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.13...v1.0.14-alpha.1) (2026-12-02)

### Bug Fixes

* **account:** save a resource whose name another user of the account owns ([9e18e93](https://github.com/smarter-sh/smarter/commit/9e18e9350eaacd81a4c92c7add412c559961d708)), closes [#1132](https://github.com/smarter-sh/smarter/issues/1132) [#1133](https://github.com/smarter-sh/smarter/issues/1133) [#1132](https://github.com/smarter-sh/smarter/issues/1132) [#1133](https://github.com/smarter-sh/smarter/issues/1133)
* **secret:** name a Secret as "Secret <name>" in every receiver's log message ([f0e0b6b](https://github.com/smarter-sh/smarter/commit/f0e0b6b428568f37145c12d37504702eb6c9b6af)), closes [#1135](https://github.com/smarter-sh/smarter/issues/1135) [#1135](https://github.com/smarter-sh/smarter/issues/1135)

## [1.0.13](https://github.com/smarter-sh/smarter/compare/v1.0.12...v1.0.13) (2026-12-01)

### Bug Fixes

* **dashboard:** end open log streams when the server shuts down ([ee92d4a](https://github.com/smarter-sh/smarter/commit/ee92d4ad5652c5464f7e4ae08d40e4a00b7dbbdb))
* **drf:** log the api key owner by user id, not by username, in token authentication ([1f1d24e](https://github.com/smarter-sh/smarter/commit/1f1d24e17e397707b83e5cb332660694c4ab3c60)), closes [#1056](https://github.com/smarter-sh/smarter/issues/1056) [#1070](https://github.com/smarter-sh/smarter/issues/1070) [#1124](https://github.com/smarter-sh/smarter/issues/1124)
* **helm:** size the api apart from the workers with api.replicaCount ([c9866b2](https://github.com/smarter-sh/smarter/commit/c9866b29a6eec78d6be379cce5d918b2b32c6d9e))
* **infrastructure:** name why kubectl could not read the namespace ([0c7ccc0](https://github.com/smarter-sh/smarter/commit/0c7ccc0e66ded2e4967c2380dc91ad017debf7be))
* **settings:** don't warn about SMTP in pods that send no email ([72b55e8](https://github.com/smarter-sh/smarter/commit/72b55e8a15552b1cc623bc4ebdb9ae76ecad87b7)), closes [#1069](https://github.com/smarter-sh/smarter/issues/1069)

### Refactoring

* **settings:** move overrides and utils into a utils package ([e4e4fd2](https://github.com/smarter-sh/smarter/commit/e4e4fd2c943118f7df45e3ce5df3949f13f16a11))
* **settings:** rename the applications and database modules ([76005a5](https://github.com/smarter-sh/smarter/commit/76005a5cf0e6e8aeefff27678ee1af257e55ab7f))
* **settings:** split base.py into a package of modules by subject ([322e2e7](https://github.com/smarter-sh/smarter/commit/322e2e7c878ae94cce732aabf8d442aeaefac49e))

## [1.0.13-alpha.5](https://github.com/smarter-sh/smarter/compare/v1.0.13-alpha.4...v1.0.13-alpha.5) (2026-12-01)

### Bug Fixes

* **infrastructure:** name why kubectl could not read the namespace ([0c7ccc0](https://github.com/smarter-sh/smarter/commit/0c7ccc0e66ded2e4967c2380dc91ad017debf7be))

## [1.0.13-alpha.4](https://github.com/smarter-sh/smarter/compare/v1.0.13-alpha.3...v1.0.13-alpha.4) (2026-12-01)

### Bug Fixes

* **settings:** don't warn about SMTP in pods that send no email ([72b55e8](https://github.com/smarter-sh/smarter/commit/72b55e8a15552b1cc623bc4ebdb9ae76ecad87b7)), closes [#1069](https://github.com/smarter-sh/smarter/issues/1069)

## [1.0.13-alpha.3](https://github.com/smarter-sh/smarter/compare/v1.0.13-alpha.2...v1.0.13-alpha.3) (2026-12-01)

### Bug Fixes

* **dashboard:** end open log streams when the server shuts down ([ee92d4a](https://github.com/smarter-sh/smarter/commit/ee92d4ad5652c5464f7e4ae08d40e4a00b7dbbdb))

## [1.0.13-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.13-alpha.1...v1.0.13-alpha.2) (2026-12-01)

### Bug Fixes

* **drf:** log the api key owner by user id, not by username, in token authentication ([1f1d24e](https://github.com/smarter-sh/smarter/commit/1f1d24e17e397707b83e5cb332660694c4ab3c60)), closes [#1056](https://github.com/smarter-sh/smarter/issues/1056) [#1070](https://github.com/smarter-sh/smarter/issues/1070) [#1124](https://github.com/smarter-sh/smarter/issues/1124)

## [1.0.13-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.12...v1.0.13-alpha.1) (2026-11-30)

### Bug Fixes

* **helm:** size the api apart from the workers with api.replicaCount ([c9866b2](https://github.com/smarter-sh/smarter/commit/c9866b29a6eec78d6be379cce5d918b2b32c6d9e))

### Refactoring

* **settings:** move overrides and utils into a utils package ([e4e4fd2](https://github.com/smarter-sh/smarter/commit/e4e4fd2c943118f7df45e3ce5df3949f13f16a11))
* **settings:** rename the applications and database modules ([76005a5](https://github.com/smarter-sh/smarter/commit/76005a5cf0e6e8aeefff27678ee1af257e55ab7f))
* **settings:** split base.py into a package of modules by subject ([322e2e7](https://github.com/smarter-sh/smarter/commit/322e2e7c878ae94cce732aabf8d442aeaefac49e))

## [1.0.12](https://github.com/smarter-sh/smarter/compare/v1.0.11...v1.0.12) (2026-11-30)

### Bug Fixes

* **helm:** rename smarter-smarter-job-db-init to smarter-job-init ([ca7a647](https://github.com/smarter-sh/smarter/commit/ca7a6476d61a37275148eb35dbfc72da6a4cbb0e))
* **settings:** log what each pod was given and how it authenticates ([6733983](https://github.com/smarter-sh/smarter/commit/67339832b9ab578f86d09d8e295e76136894e96b))

### Performance

* **helm:** size the memory requests to measured use ([c85483c](https://github.com/smarter-sh/smarter/commit/c85483ca235708acc80b94b8276e28ac0615d328)), closes [#1118](https://github.com/smarter-sh/smarter/issues/1118)

## [1.0.12-alpha.3](https://github.com/smarter-sh/smarter/compare/v1.0.12-alpha.2...v1.0.12-alpha.3) (2026-11-30)

### Bug Fixes

* **settings:** log what each pod was given and how it authenticates ([6733983](https://github.com/smarter-sh/smarter/commit/67339832b9ab578f86d09d8e295e76136894e96b))

## [1.0.12-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.12-alpha.1...v1.0.12-alpha.2) (2026-11-30)

### Performance

* **helm:** size the memory requests to measured use ([c85483c](https://github.com/smarter-sh/smarter/commit/c85483ca235708acc80b94b8276e28ac0615d328)), closes [#1118](https://github.com/smarter-sh/smarter/issues/1118)

## [1.0.12-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.11...v1.0.12-alpha.1) (2026-11-30)

### Bug Fixes

* **helm:** rename smarter-smarter-job-db-init to smarter-job-init ([ca7a647](https://github.com/smarter-sh/smarter/commit/ca7a6476d61a37275148eb35dbfc72da6a4cbb0e))

## [1.0.11](https://github.com/smarter-sh/smarter/compare/v1.0.10...v1.0.11) (2026-11-29)

### Bug Fixes

* **helm:** size the scalable deployments with one global.replicaCount ([67e51b8](https://github.com/smarter-sh/smarter/commit/67e51b83f66d87d231702712949b8331acb913e0))
* init job waits for the database; manifests keep their emoji ([d2a48e7](https://github.com/smarter-sh/smarter/commit/d2a48e7852d30204fb17e234a6ac2715e402dc7a))

## [1.0.11-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.10...v1.0.11-alpha.1) (2026-11-29)

### Bug Fixes

* **helm:** size the scalable deployments with one global.replicaCount ([67e51b8](https://github.com/smarter-sh/smarter/commit/67e51b83f66d87d231702712949b8331acb913e0))
* init job waits for the database; manifests keep their emoji ([d2a48e7](https://github.com/smarter-sh/smarter/commit/d2a48e7852d30204fb17e234a6ac2715e402dc7a))

## [1.0.10](https://github.com/smarter-sh/smarter/compare/v1.0.9...v1.0.10) (2026-11-29)

### Refactoring

* **account:** group the app's modules into subpackages ([4076d6a](https://github.com/smarter-sh/smarter/commit/4076d6a4a8ae38b96dc477605dd1352aaf9932cb))

### Performance

* **helm:** request 250m CPU per api pod, and document node sizing ([4a6839b](https://github.com/smarter-sh/smarter/commit/4a6839b5cbb19b83585cf5b9f33b20484045aaba))

## [1.0.10-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.9...v1.0.10-alpha.1) (2026-11-29)

### Refactoring

* **account:** group the app's modules into subpackages ([4076d6a](https://github.com/smarter-sh/smarter/commit/4076d6a4a8ae38b96dc477605dd1352aaf9932cb))

### Performance

* **helm:** request 250m CPU per api pod, and document node sizing ([4a6839b](https://github.com/smarter-sh/smarter/commit/4a6839b5cbb19b83585cf5b9f33b20484045aaba))

## [1.0.9](https://github.com/smarter-sh/smarter/compare/v1.0.8...v1.0.9) (2026-11-29)

### Bug Fixes

* **dashboard:** end the server log stream, rather than crash, when Redis is lost ([2d401f7](https://github.com/smarter-sh/smarter/commit/2d401f7b9cd653bcb15bded704b74d56c622abe6)), closes [#1115](https://github.com/smarter-sh/smarter/issues/1115)

### Refactoring

* end the name of every exception class in Error ([625d50e](https://github.com/smarter-sh/smarter/commit/625d50e89c04c95dc6e3ad7b6e292ca7c420119f))

### Performance

* **celery:** freeze the worker's objects before the pool forks ([e4fa111](https://github.com/smarter-sh/smarter/commit/e4fa1112ecb079cab3513a2162c3e0c0ae974c5a))
* **helm:** run the tool worker on threads, and one app worker per pod ([eeb6ec2](https://github.com/smarter-sh/smarter/commit/eeb6ec2bf3be589c9eba7e6eb9843a7932bcc7f7)), closes [#1118](https://github.com/smarter-sh/smarter/issues/1118)
* import heavy packages where they are used, and drop pandas ([d54f33b](https://github.com/smarter-sh/smarter/commit/d54f33b83146e2b1efd8e4bcea07eb86e2c55ccd))

## [1.0.9-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.9-alpha.1...v1.0.9-alpha.2) (2026-11-29)

### Bug Fixes

* **dashboard:** end the server log stream, rather than crash, when Redis is lost ([2d401f7](https://github.com/smarter-sh/smarter/commit/2d401f7b9cd653bcb15bded704b74d56c622abe6)), closes [#1115](https://github.com/smarter-sh/smarter/issues/1115)

## [1.0.9-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.8...v1.0.9-alpha.1) (2026-11-29)

### Refactoring

* end the name of every exception class in Error ([625d50e](https://github.com/smarter-sh/smarter/commit/625d50e89c04c95dc6e3ad7b6e292ca7c420119f))

### Performance

* **celery:** freeze the worker's objects before the pool forks ([e4fa111](https://github.com/smarter-sh/smarter/commit/e4fa1112ecb079cab3513a2162c3e0c0ae974c5a))
* **helm:** run the tool worker on threads, and one app worker per pod ([eeb6ec2](https://github.com/smarter-sh/smarter/commit/eeb6ec2bf3be589c9eba7e6eb9843a7932bcc7f7)), closes [#1118](https://github.com/smarter-sh/smarter/issues/1118)
* import heavy packages where they are used, and drop pandas ([d54f33b](https://github.com/smarter-sh/smarter/commit/d54f33b83146e2b1efd8e4bcea07eb86e2c55ccd))

## [1.0.8](https://github.com/smarter-sh/smarter/compare/v1.0.7...v1.0.8) (2026-11-29)

### Bug Fixes

* **cache:** fail fast while Redis can't be reached, via a breaker ([daa01b3](https://github.com/smarter-sh/smarter/commit/daa01b32734419566947b42c7757ca22820352b9)), closes [#941](https://github.com/smarter-sh/smarter/issues/941) [#1052](https://github.com/smarter-sh/smarter/issues/1052) [#1091](https://github.com/smarter-sh/smarter/issues/1091) [#940](https://github.com/smarter-sh/smarter/issues/940)
* **cache:** look up a cache client's circuit breaker on each command ([b2c8ac5](https://github.com/smarter-sh/smarter/commit/b2c8ac510f8edb0fca971c13941aafe0c0baff60))

### Refactoring

* **journal:** queue the journal entry from tasks/queue.py ([80b07ca](https://github.com/smarter-sh/smarter/commit/80b07ca9efc2340a06b732123743ca080b0b3a39)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **llmclient:** check in queue.py; patch tasks once in tests ([291938b](https://github.com/smarter-sh/smarter/commit/291938b36c3fc7e7c08a250dbe2881966f240ad4)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **llmclient:** export only the queue functions from tasks ([8024d37](https://github.com/smarter-sh/smarter/commit/8024d37cca497d34335c0a638c65bd8cd0be8ec1))
* **llmclient:** queue every llmclient task from tasks/queue.py ([027f880](https://github.com/smarter-sh/smarter/commit/027f880c0cff970b9d3b669a2f6c34d2d7c851f8)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098) [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **llmhost:** queue llmhost's re-queues from queue.py ([78903ba](https://github.com/smarter-sh/smarter/commit/78903ba4b08be0f065d7e0e5d630472cf8d6fefe)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098) [#1080](https://github.com/smarter-sh/smarter/issues/1080)
* **llmtool:** queue the plugin and tool-call tasks from queue.py ([a812c41](https://github.com/smarter-sh/smarter/commit/a812c41bba7bbc3dc15eb67033cc9be284129198)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **mcpclient:** queue the MCPClient refresh from queue.py ([d818c50](https://github.com/smarter-sh/smarter/commit/d818c50e4265d046dfbfba31c1bf70b5efd44ccc)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **mcpserver:** export only the queue functions from tasks ([d9b63cc](https://github.com/smarter-sh/smarter/commit/d9b63ccdc9ba9586d0ab75027f03dd7234c5ef4c))
* **mcpserver:** queue the indexing tasks from tasks/queue.py ([a0b2c46](https://github.com/smarter-sh/smarter/commit/a0b2c4648a7101cc74a8a2880a39bf52b3e83989)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **orchestrator:** start a run from tasks/queue.py ([2e36c92](https://github.com/smarter-sh/smarter/commit/2e36c92898f196b15cfb5165a8e80ce68adf5849)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **tasks:** queue provider and prompt tasks from queue.py ([5ca4c30](https://github.com/smarter-sh/smarter/commit/5ca4c3085c90c3907f45c2ca1858eb261e88ed1d)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)
* **tasks:** queue vectorstore and account tasks from queue.py ([34e301c](https://github.com/smarter-sh/smarter/commit/34e301cb8af62883f0d881b2ec6f33b1e53befd3)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098)

## [1.0.8-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.8-alpha.1...v1.0.8-alpha.2) (2026-11-29)

### Bug Fixes

* **cache:** look up a cache client's circuit breaker on each command ([b2c8ac5](https://github.com/smarter-sh/smarter/commit/b2c8ac510f8edb0fca971c13941aafe0c0baff60))

### Refactoring

* **llmclient:** queue every llmclient task from tasks/queue.py ([027f880](https://github.com/smarter-sh/smarter/commit/027f880c0cff970b9d3b669a2f6c34d2d7c851f8)), closes [#1098](https://github.com/smarter-sh/smarter/issues/1098) [#1098](https://github.com/smarter-sh/smarter/issues/1098)

## [1.0.8-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.7...v1.0.8-alpha.1) (2026-11-29)

### Bug Fixes

* **cache:** fail fast while Redis can't be reached, via a breaker ([daa01b3](https://github.com/smarter-sh/smarter/commit/daa01b32734419566947b42c7757ca22820352b9)), closes [#941](https://github.com/smarter-sh/smarter/issues/941) [#1052](https://github.com/smarter-sh/smarter/issues/1052) [#1091](https://github.com/smarter-sh/smarter/issues/1091) [#940](https://github.com/smarter-sh/smarter/issues/940)

## [1.0.7](https://github.com/smarter-sh/smarter/compare/v1.0.6...v1.0.7) (2026-11-29)

### Bug Fixes

* **helm:** let KEDA's Redis user run its length script ([c54d5ff](https://github.com/smarter-sh/smarter/commit/c54d5ffb950d314ea2b9636bed06e1ac43ecaaaf))

## [1.0.7-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.6...v1.0.7-alpha.1) (2026-11-29)

### Bug Fixes

* **helm:** let KEDA's Redis user run its length script ([c54d5ff](https://github.com/smarter-sh/smarter/commit/c54d5ffb950d314ea2b9636bed06e1ac43ecaaaf))

## [1.0.6](https://github.com/smarter-sh/smarter/compare/v1.0.5...v1.0.6) (2026-11-28)

### Bug Fixes

* **helm:** scale the Celery workers on their queue length with KEDA ([12c016b](https://github.com/smarter-sh/smarter/commit/12c016b47d8d39e01dba9a35ca51fa12d480f185))

## [1.0.6-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.5...v1.0.6-alpha.1) (2026-11-28)

### Bug Fixes

* **helm:** scale the Celery workers on their queue length with KEDA ([12c016b](https://github.com/smarter-sh/smarter/commit/12c016b47d8d39e01dba9a35ca51fa12d480f185))

## [1.0.5](https://github.com/smarter-sh/smarter/compare/v1.0.4...v1.0.5) (2026-11-28)

### Bug Fixes

* **account:** say the data export link works for one hour ([ede19ec](https://github.com/smarter-sh/smarter/commit/ede19ec79bd6610bc4957e3e0a7b6ebbd2f7f30e))

## [1.0.5-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.4...v1.0.5-alpha.1) (2026-11-28)

### Bug Fixes

* **account:** say the data export link works for one hour ([ede19ec](https://github.com/smarter-sh/smarter/commit/ede19ec79bd6610bc4957e3e0a7b6ebbd2f7f30e))

## [1.0.4](https://github.com/smarter-sh/smarter/compare/v1.0.3...v1.0.4) (2026-11-28)

### Bug Fixes

* **helm:** add the egress proxy, Smokescreen, in report mode ([f3d35f6](https://github.com/smarter-sh/smarter/commit/f3d35f6c91e302944de55ed69bc14de915430162)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085)

## [1.0.4-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.3...v1.0.4-alpha.1) (2026-11-28)

### Bug Fixes

* **helm:** add the egress proxy, Smokescreen, in report mode ([f3d35f6](https://github.com/smarter-sh/smarter/commit/f3d35f6c91e302944de55ed69bc14de915430162)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085)

## [1.0.3](https://github.com/smarter-sh/smarter/compare/v1.0.2...v1.0.3) (2026-11-28)

### Bug Fixes

* **helm:** give each small pod only the settings it reads ([38eb208](https://github.com/smarter-sh/smarter/commit/38eb208dd1221f662a5b2cf9abf28176b06a6e1a)), closes [#1103](https://github.com/smarter-sh/smarter/issues/1103)

## [1.0.3-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.2...v1.0.3-alpha.1) (2026-11-28)

### Bug Fixes

* **helm:** give each small pod only the settings it reads ([38eb208](https://github.com/smarter-sh/smarter/commit/38eb208dd1221f662a5b2cf9abf28176b06a6e1a)), closes [#1103](https://github.com/smarter-sh/smarter/issues/1103)

## [1.0.2](https://github.com/smarter-sh/smarter/compare/v1.0.1...v1.0.2) (2026-11-28)

### Bug Fixes

* **helm:** give the restricted workers only the settings they read ([082ca37](https://github.com/smarter-sh/smarter/commit/082ca3747d024038b447552aaaf1b482c4b4b3ce))
* **llmtool:** send MCP catalogs and vectorstores through the runner ([cdfc2fc](https://github.com/smarter-sh/smarter/commit/cdfc2fc4b3fa8353649cb003a71efa4ff6c9a94c)), closes [#1081](https://github.com/smarter-sh/smarter/issues/1081) [#1082](https://github.com/smarter-sh/smarter/issues/1082) [#1082](https://github.com/smarter-sh/smarter/issues/1082) [#1099](https://github.com/smarter-sh/smarter/issues/1099)

## [1.0.2-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.1...v1.0.2-alpha.1) (2026-11-28)

### Bug Fixes

* **helm:** give the restricted workers only the settings they read ([082ca37](https://github.com/smarter-sh/smarter/commit/082ca3747d024038b447552aaaf1b482c4b4b3ce))
* **llmtool:** send MCP catalogs and vectorstores through the runner ([cdfc2fc](https://github.com/smarter-sh/smarter/commit/cdfc2fc4b3fa8353649cb003a71efa4ff6c9a94c)), closes [#1081](https://github.com/smarter-sh/smarter/issues/1081) [#1082](https://github.com/smarter-sh/smarter/issues/1082) [#1082](https://github.com/smarter-sh/smarter/issues/1082) [#1099](https://github.com/smarter-sh/smarter/issues/1099)

## [1.0.1](https://github.com/smarter-sh/smarter/compare/v1.0.0...v1.0.1) (2026-11-28)

### Bug Fixes

- **helm:** give each kind of pod its own IAM role ([5d649e9](https://github.com/smarter-sh/smarter/commit/5d649e9144130952f49370fb6621ee0c0a573d7d)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084)

## [1.0.1-alpha.1](https://github.com/smarter-sh/smarter/compare/v1.0.0...v1.0.1-alpha.1) (2026-11-28)

### Bug Fixes

- **helm:** give each kind of pod its own IAM role ([5d649e9](https://github.com/smarter-sh/smarter/commit/5d649e9144130952f49370fb6621ee0c0a573d7d)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084)

## [1.0.0](https://github.com/smarter-sh/smarter/compare/v0.48.15...v1.0.0) (2026-11-28)

### ⚠ BREAKING CHANGES

- **vectorstore:** to the REST api (pre-1.0, so no breaking-change marker): POST /api/v1/vectorstores/{id}/undeploy/ now answers 202 instead of 200, with the message Undeploy queued. and the status unchanged until the worker has stopped serving. The console's delete answers 200 with Vectorstore N is being deleted. for a deployed one. openapi.json is regenerated with make api-contract: undeploy's description and status changed. The SDKs that copy it pick this up with make contracts. The cli's undeploy and delete return the same journaled response, with the queued message.

Tests:

- VectorstoreTestBase patches the three new tasks' .delay for each test (provision_task, undeploy_task, delete_vectorstore_task), as it does deploy_vectorstore's, so nothing reaches a worker. A test runs a task itself, as deploy_now does a deploy's checks.

- test_tasks.py: provision_vectorstore applies the server, and records a cluster error; undeploy_vectorstore stops serving, and records a failure keeping the status; delete_vectorstore deletes the vectorstore, its Secret and its volume; a deletionProtection enabled since, or a backend error, keeps the vectorstore with why; and each returns None or False for a vectorstore that no longer exists.

- test_service.py: queue_provision and queue_undeploy record their message and queue their task, and the cluster sees no apply and no delete; queue_delete queues for a deployed vectorstore, deletes one never deployed at once, and refuses a protected one.

- The broker's lifecycle, the REST api's undeploy, the OpenAPI contract test and the console's delete now assert that the request queues, writes nothing to the cluster, and answers with the queued message or 202, then run the task and assert its result. The console's delete also deletes a never-deployed vectorstore at once.

- make docker-test: 8367 tests in 9 shards, OK; the vectorstore app alone, 112. The pre-commit hooks and check-docs.sh pass. Not run by hand: a self-hosted deploy, which would create a Qdrant server and volume in the shared cluster's smarter-local namespace.

Docs: the Vectorstore page says that undeploy and delete return at once, what the status message says until the worker is done, that a deployed Vectorstore is listed, deleting, until its database is destroyed, and that a changed self-hosted spec is applied by the worker. ADR-038's inventory of the app's cluster writes records that the vectorstore's are infrastructure tasks too, so the app only reads the cluster.

Co-authored-by: Lawrence McDaniel <lpm0073@gmail.com>

- **llmhost:** to the REST api (pre-1.0, so no breaking-change marker): POST /api/v1/llmhosts/{id}/undeploy/ now answers 202 instead of 200, and DELETE /api/v1/llmhosts/{id}/ answers 202 instead of 204. Deploy already answered 202. All three return before the infrastructure worker has acted, so a client follows the status, whose message is the queued one until the task replaces it. openapi.json is regenerated with make api-contract: the two descriptions and undeploy's status changed. The SDKs that copy it (smarter-python, smarter-nodejs, smarter-golang) pick this up with make contracts. The cli's deploy, undeploy and delete return the same journaled response as before, with the queued message.

Tests:

- New InMemoryLLMHostInfrastructureMixin (tests/base_classes.py) owns the in-memory cluster and node groups, disables DNS, and patches the .delay of each queued task to run it in the test process, and reconcile_llmhost_compute.apply_async to record only. It is listed last among the bases, so it is set up before any fixture is created and torn down after every fixture is deleted. That matters because deleting a compute, e.g. when the test account's deletion cascades, now queues delete_llmhost_nodegroup, and an unpatched .delay would reach a shard's real infrastructure worker. holding_queued_tasks() records the tasks without running them, so a test can see what the request alone did. LLMHostTestBase and both broker test classes use it, in place of their own copies of that setup, and it also resets the backends before each test.

- New test_tasks_queue.py: each queue function queues its task and writes nothing to the cluster; refuses at once on a missing Secret or an unreachable cluster, queuing nothing; delete allows an undeployed LLMHost without the cluster and refuses a deployed one; the receiver queues the node group's deletion by name, and not for an absent node group; and the admin action queues and reports.

- test_tasks.py: a launch, destroy or delete that fails in the task is recorded on the LLMHost; delete_llmhost deletes the LLMHost and its resources and reconciles the compute; delete_llmhost_nodegroup succeeds, and logs a cloud error; every task keeps its name. Its own apply_async patch gave way to the mixin's.

- The broker and api tests: the response carries the queued message, the task's result shows in describe, the status and the in-memory cluster, and with the tasks held the request applies, deletes and creates nothing. The compute broker's node group error is now the task's: logged, and the reconcile queued again.

- make docker-test: 8361 tests in 9 shards, OK; the llmhost app alone, 256. The pre-commit hooks and check-docs.sh pass. Not run by hand: a real deploy, because the dev stack's infrastructure worker would launch on the shared EKS cluster and could add a billable GPU node.

Docs: the LLMHost page says what deploy checks at once, that the worker launches and undeploys, and how delete behaves until the worker is done. The tasks reference is one page per module. ADR-038's inventory of the app's cluster writes records that the LLMHost and LLMHostCompute writes are infrastructure tasks now, and that the vectorstore's remain.

Follow-ups: the vectorstore's apply (re-provisioning a self-hosted server), undeploy and delete, from the broker, the REST api and the console's list view, are the rest of #1080. ComputeProvisioner.delete_nodegroup is now called only by its test.

Co-authored-by: Lawrence McDaniel <lpm0073@gmail.com>

### Bug Fixes

- **cache:** serve the console and LLMClients while Redis is down ([508e4f7](https://github.com/smarter-sh/smarter/commit/508e4f7702af4abddeccc4147350faed8320251f)), closes [#1052](https://github.com/smarter-sh/smarter/issues/1052) [#1052](https://github.com/smarter-sh/smarter/issues/1052)
- **celery:** each worker registers only its own queue's tasks ([ab4d0cf](https://github.com/smarter-sh/smarter/commit/ab4d0cfdc134519b2308e0a57d85f040b41fb41c))
- **celery:** prefetch one task per process, and never sleep in a task ([80bc4d8](https://github.com/smarter-sh/smarter/commit/80bc4d8c04f9266856f8ac6edddd2d71eeed3ecf)), closes [#1097](https://github.com/smarter-sh/smarter/issues/1097) [#1097](https://github.com/smarter-sh/smarter/issues/1097)
- **helm:** give each kind of pod a Secret of its own credentials ([b130796](https://github.com/smarter-sh/smarter/commit/b130796b00f1f8a5417a2550e8b87cd76d0809cb)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084)
- **helm:** give each kind of pod its own ServiceAccount and Role ([e6258f3](https://github.com/smarter-sh/smarter/commit/e6258f37a1f12e4175f04d77a785a024a6df3e96)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084) [smarter-sh/smarter-infrastructure#21](https://github.com/smarter-sh/smarter-infrastructure/issues/21) [#1080](https://github.com/smarter-sh/smarter/issues/1080) [smarter-sh/smarter-infrastructure#21](https://github.com/smarter-sh/smarter-infrastructure/issues/21)
- **llmhost:** queue LLMHost and compute writes for the infra worker ([e49c17a](https://github.com/smarter-sh/smarter/commit/e49c17a25376a478118a72fba75bf42b1292680a)), closes [#1080](https://github.com/smarter-sh/smarter/issues/1080) [#1084](https://github.com/smarter-sh/smarter/issues/1084)
- **secret:** bootstrap the app keys from a Kubernetes Secret ([24932d1](https://github.com/smarter-sh/smarter/commit/24932d1b62a8b582e7d10c720d32d4e14e327bfe))
- **settings:** say which pods hold each credential (ADR-038, phase 3) ([7bb6904](https://github.com/smarter-sh/smarter/commit/7bb6904395aeffd342f2809ce78234a4c0f7c8e2)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084)
- **vectorstore:** queue cluster writes for the infrastructure worker ([f2e2344](https://github.com/smarter-sh/smarter/commit/f2e2344e7819165ad9d8ced9a9944dc275343964)), closes [#1080](https://github.com/smarter-sh/smarter/issues/1080) [#1084](https://github.com/smarter-sh/smarter/issues/1084)

## [1.0.0-alpha.7](https://github.com/smarter-sh/smarter/compare/v1.0.0-alpha.6...v1.0.0-alpha.7) (2026-11-28)

### Bug Fixes

- **helm:** give each kind of pod its own ServiceAccount and Role ([e6258f3](https://github.com/smarter-sh/smarter/commit/e6258f37a1f12e4175f04d77a785a024a6df3e96)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084) [smarter-sh/smarter-infrastructure#21](https://github.com/smarter-sh/smarter-infrastructure/issues/21) [#1080](https://github.com/smarter-sh/smarter/issues/1080) [smarter-sh/smarter-infrastructure#21](https://github.com/smarter-sh/smarter-infrastructure/issues/21)

## [1.0.0-alpha.6](https://github.com/smarter-sh/smarter/compare/v1.0.0-alpha.5...v1.0.0-alpha.6) (2026-11-28)

### Bug Fixes

- **helm:** give each kind of pod a Secret of its own credentials ([b130796](https://github.com/smarter-sh/smarter/commit/b130796b00f1f8a5417a2550e8b87cd76d0809cb)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084)

## [1.0.0-alpha.5](https://github.com/smarter-sh/smarter/compare/v1.0.0-alpha.4...v1.0.0-alpha.5) (2026-11-28)

### Bug Fixes

- **secret:** bootstrap the app keys from a Kubernetes Secret ([24932d1](https://github.com/smarter-sh/smarter/commit/24932d1b62a8b582e7d10c720d32d4e14e327bfe))

## [1.0.0-alpha.4](https://github.com/smarter-sh/smarter/compare/v1.0.0-alpha.3...v1.0.0-alpha.4) (2026-11-28)

### Bug Fixes

- **settings:** say which pods hold each credential (ADR-038, phase 3) ([7bb6904](https://github.com/smarter-sh/smarter/commit/7bb6904395aeffd342f2809ce78234a4c0f7c8e2)), closes [#1084](https://github.com/smarter-sh/smarter/issues/1084)

## [1.0.0-alpha.3](https://github.com/smarter-sh/smarter/compare/v1.0.0-alpha.2...v1.0.0-alpha.3) (2026-11-28)

### Bug Fixes

- **celery:** prefetch one task per process, and never sleep in a task ([80bc4d8](https://github.com/smarter-sh/smarter/commit/80bc4d8c04f9266856f8ac6edddd2d71eeed3ecf)), closes [#1097](https://github.com/smarter-sh/smarter/issues/1097) [#1097](https://github.com/smarter-sh/smarter/issues/1097)

## [1.0.0-alpha.2](https://github.com/smarter-sh/smarter/compare/v1.0.0-alpha.1...v1.0.0-alpha.2) (2026-11-28)

### ⚠ BREAKING CHANGES

- **vectorstore:** to the REST api (pre-1.0, so no breaking-change marker): POST /api/v1/vectorstores/{id}/undeploy/ now answers 202 instead of 200, with the message Undeploy queued. and the status unchanged until the worker has stopped serving. The console's delete answers 200 with Vectorstore N is being deleted. for a deployed one. openapi.json is regenerated with make api-contract: undeploy's description and status changed. The SDKs that copy it pick this up with make contracts. The cli's undeploy and delete return the same journaled response, with the queued message.

Tests:

- VectorstoreTestBase patches the three new tasks' .delay for each test (provision_task, undeploy_task, delete_vectorstore_task), as it does deploy_vectorstore's, so nothing reaches a worker. A test runs a task itself, as deploy_now does a deploy's checks.

- test_tasks.py: provision_vectorstore applies the server, and records a cluster error; undeploy_vectorstore stops serving, and records a failure keeping the status; delete_vectorstore deletes the vectorstore, its Secret and its volume; a deletionProtection enabled since, or a backend error, keeps the vectorstore with why; and each returns None or False for a vectorstore that no longer exists.

- test_service.py: queue_provision and queue_undeploy record their message and queue their task, and the cluster sees no apply and no delete; queue_delete queues for a deployed vectorstore, deletes one never deployed at once, and refuses a protected one.

- The broker's lifecycle, the REST api's undeploy, the OpenAPI contract test and the console's delete now assert that the request queues, writes nothing to the cluster, and answers with the queued message or 202, then run the task and assert its result. The console's delete also deletes a never-deployed vectorstore at once.

- make docker-test: 8367 tests in 9 shards, OK; the vectorstore app alone, 112. The pre-commit hooks and check-docs.sh pass. Not run by hand: a self-hosted deploy, which would create a Qdrant server and volume in the shared cluster's smarter-local namespace.

Docs: the Vectorstore page says that undeploy and delete return at once, what the status message says until the worker is done, that a deployed Vectorstore is listed, deleting, until its database is destroyed, and that a changed self-hosted spec is applied by the worker. ADR-038's inventory of the app's cluster writes records that the vectorstore's are infrastructure tasks too, so the app only reads the cluster.

Co-authored-by: Lawrence McDaniel <lpm0073@gmail.com>

### Bug Fixes

- **vectorstore:** queue cluster writes for the infrastructure worker ([f2e2344](https://github.com/smarter-sh/smarter/commit/f2e2344e7819165ad9d8ced9a9944dc275343964)), closes [#1080](https://github.com/smarter-sh/smarter/issues/1080) [#1084](https://github.com/smarter-sh/smarter/issues/1084)

## [1.0.0-alpha.1](https://github.com/smarter-sh/smarter/compare/v0.48.16-alpha.2...v1.0.0-alpha.1) (2026-11-28)

### ⚠ BREAKING CHANGES

- **llmhost:** to the REST api (pre-1.0, so no breaking-change marker): POST /api/v1/llmhosts/{id}/undeploy/ now answers 202 instead of 200, and DELETE /api/v1/llmhosts/{id}/ answers 202 instead of 204. Deploy already answered 202. All three return before the infrastructure worker has acted, so a client follows the status, whose message is the queued one until the task replaces it. openapi.json is regenerated with make api-contract: the two descriptions and undeploy's status changed. The SDKs that copy it (smarter-python, smarter-nodejs, smarter-golang) pick this up with make contracts. The cli's deploy, undeploy and delete return the same journaled response as before, with the queued message.

Tests:

- New InMemoryLLMHostInfrastructureMixin (tests/base_classes.py) owns the in-memory cluster and node groups, disables DNS, and patches the .delay of each queued task to run it in the test process, and reconcile_llmhost_compute.apply_async to record only. It is listed last among the bases, so it is set up before any fixture is created and torn down after every fixture is deleted. That matters because deleting a compute, e.g. when the test account's deletion cascades, now queues delete_llmhost_nodegroup, and an unpatched .delay would reach a shard's real infrastructure worker. holding_queued_tasks() records the tasks without running them, so a test can see what the request alone did. LLMHostTestBase and both broker test classes use it, in place of their own copies of that setup, and it also resets the backends before each test.

- New test_tasks_queue.py: each queue function queues its task and writes nothing to the cluster; refuses at once on a missing Secret or an unreachable cluster, queuing nothing; delete allows an undeployed LLMHost without the cluster and refuses a deployed one; the receiver queues the node group's deletion by name, and not for an absent node group; and the admin action queues and reports.

- test_tasks.py: a launch, destroy or delete that fails in the task is recorded on the LLMHost; delete_llmhost deletes the LLMHost and its resources and reconciles the compute; delete_llmhost_nodegroup succeeds, and logs a cloud error; every task keeps its name. Its own apply_async patch gave way to the mixin's.

- The broker and api tests: the response carries the queued message, the task's result shows in describe, the status and the in-memory cluster, and with the tasks held the request applies, deletes and creates nothing. The compute broker's node group error is now the task's: logged, and the reconcile queued again.

- make docker-test: 8361 tests in 9 shards, OK; the llmhost app alone, 256. The pre-commit hooks and check-docs.sh pass. Not run by hand: a real deploy, because the dev stack's infrastructure worker would launch on the shared EKS cluster and could add a billable GPU node.

Docs: the LLMHost page says what deploy checks at once, that the worker launches and undeploys, and how delete behaves until the worker is done. The tasks reference is one page per module. ADR-038's inventory of the app's cluster writes records that the LLMHost and LLMHostCompute writes are infrastructure tasks now, and that the vectorstore's remain.

Follow-ups: the vectorstore's apply (re-provisioning a self-hosted server), undeploy and delete, from the broker, the REST api and the console's list view, are the rest of #1080. ComputeProvisioner.delete_nodegroup is now called only by its test.

Co-authored-by: Lawrence McDaniel <lpm0073@gmail.com>

### Bug Fixes

- **llmhost:** queue LLMHost and compute writes for the infra worker ([e49c17a](https://github.com/smarter-sh/smarter/commit/e49c17a25376a478118a72fba75bf42b1292680a)), closes [#1080](https://github.com/smarter-sh/smarter/issues/1080) [#1084](https://github.com/smarter-sh/smarter/issues/1084)
