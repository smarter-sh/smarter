# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



## [1.8.2](https://github.com/smarter-sh/smarter/compare/v1.8.1...v1.8.2) (2026-12-16)

### Bug Fixes

* **deploy:** sign in to Docker Hub before checking for the image ([f63b43c](https://github.com/smarter-sh/smarter/commit/f63b43c7db554d310fa282fce5d822845cf13fd7))

## [1.8.1](https://github.com/smarter-sh/smarter/compare/v1.8.0...v1.8.1) (2026-12-16)

### Bug Fixes

* **helm:** let the price checker's pricing pages through the proxy ([c45c6f9](https://github.com/smarter-sh/smarter/commit/c45c6f9a896516df2d3650accd779636337cedde)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085) [#1253](https://github.com/smarter-sh/smarter/issues/1253) [#1284](https://github.com/smarter-sh/smarter/issues/1284)
* **middleware:** throttle only probes, hold repeat probers for a day ([bfcb036](https://github.com/smarter-sh/smarter/commit/bfcb0367c7b159f4baf5fff624f9010aa10d51cf)), closes [#1280](https://github.com/smarter-sh/smarter/issues/1280) [#1091](https://github.com/smarter-sh/smarter/issues/1091) [#1279](https://github.com/smarter-sh/smarter/issues/1279) [#1282](https://github.com/smarter-sh/smarter/issues/1282)

## [1.8.0](https://github.com/smarter-sh/smarter/compare/v1.7.0...v1.8.0) (2026-12-15)

### Features

* **dashboard:** add blog, release and Slack activity widgets' apis ([352630b](https://github.com/smarter-sh/smarter/commit/352630b641ae31147226cfe54a8ae7cb32792aa6)), closes [#smarter](https://github.com/smarter-sh/smarter/issues/smarter) [#smarter](https://github.com/smarter-sh/smarter/issues/smarter)

### Bug Fixes

* **deploy:** release one image for every installation; deploy nothing ([f84c095](https://github.com/smarter-sh/smarter/commit/f84c09504a059a9a63576b3ea2cc9a3b57097059))
* **i18n:** translate new console messages, and add four docs pictures ([5dd637b](https://github.com/smarter-sh/smarter/commit/5dd637bfa7c3ded3b2854da72839535366ca9fc3))
* **proxy:** charge and report a request to its API key's account ([8f2c391](https://github.com/smarter-sh/smarter/commit/8f2c391e99e0d63fadbc71762370eab6d3b3c099))

## [1.7.0](https://github.com/smarter-sh/smarter/compare/v1.6.0...v1.7.0) (2026-12-14)

### Features

* **dashboard:** draw what guardrails, budgets and changes do ([4ef55dd](https://github.com/smarter-sh/smarter/commit/4ef55ddb21c3c6b35cfef0ffa512dcbc63d64b2c))

## [1.6.0](https://github.com/smarter-sh/smarter/compare/v1.5.7...v1.6.0) (2026-12-14)

### Features

* **account:** manage accounts and users in the web console ([8e099a2](https://github.com/smarter-sh/smarter/commit/8e099a25ab3ccf96130592970e0f78767946de2e))

### Bug Fixes

* **account:** add a switch that refuses resources shared by others ([4addbc9](https://github.com/smarter-sh/smarter/commit/4addbc90fcb482fe9d6da041d0d189e3d906c3a3))

## [1.5.7](https://github.com/smarter-sh/smarter/compare/v1.5.6...v1.5.7) (2026-12-14)

### Bug Fixes

* **deploy:** skip an unusable vendor key instead of failing ([f738394](https://github.com/smarter-sh/smarter/commit/f7383944e8d77860371781677de264496ddc44ca))

## [1.5.6](https://github.com/smarter-sh/smarter/compare/v1.5.5...v1.5.6) (2026-12-14)

### Bug Fixes

* **django:** stream static files under ASGI, not read them whole ([6904f78](https://github.com/smarter-sh/smarter/commit/6904f7853739f0ea3ede9ec2d5ffb02d2f367eb8)), closes [#1239](https://github.com/smarter-sh/smarter/issues/1239)
* **helm:** allow the AI providers' status pages through the egress proxy ([1f794dc](https://github.com/smarter-sh/smarter/commit/1f794dc52201432423bd3a7602df3f8f117fd10f)), closes [#1253](https://github.com/smarter-sh/smarter/issues/1253)
* **settings:** warn about a missing key only in the pods that are given it ([1d3ece4](https://github.com/smarter-sh/smarter/commit/1d3ece400d531bfecdecbe5524e5eb5c9b798a3b)), closes [#1237](https://github.com/smarter-sh/smarter/issues/1237)

## [1.5.5](https://github.com/smarter-sh/smarter/compare/v1.5.4...v1.5.5) (2026-12-12)

### Bug Fixes

* bump to v1.7.4 ([01ce56b](https://github.com/smarter-sh/smarter/commit/01ce56b908c1e35c911df2a5aee89cee7fa46f53))

## [1.5.4](https://github.com/smarter-sh/smarter/compare/v1.5.3...v1.5.4) (2026-12-12)

### Bug Fixes

* **account:** add a latency report, and time each journaled request ([7791912](https://github.com/smarter-sh/smarter/commit/77919128de7fb61471ea5206cecd9e393b98a6e1))
* **account:** add an errors report of the requests that failed ([c833027](https://github.com/smarter-sh/smarter/commit/c83302715398b34036001d8db76d385cdb9fa131))
* **account:** add class progress reports to the web api ([c69702f](https://github.com/smarter-sh/smarter/commit/c69702f909b9bf67df15e36693b1e6d733a0b7d5))
* **account:** add model cost, budget, credential and vector reports ([549c864](https://github.com/smarter-sh/smarter/commit/549c86440625a0cca55ccfae9d073f6880635da8))
* bump to v1.7.3 ([0c4a5e0](https://github.com/smarter-sh/smarter/commit/0c4a5e05352058a82769697ff3c07c809e2b38a2))
* **guardrail:** add guardrail reports and event review to the web api ([5120b43](https://github.com/smarter-sh/smarter/commit/5120b4332d6d3d1cdc712d1144b0bdb3a75d19ea))
* **guardrail:** stop guardrail owners reading other accounts' prompts ([2bcb9a9](https://github.com/smarter-sh/smarter/commit/2bcb9a930098c1bad9f221f0b4a99154c29b12d3))
* **llmhost:** add the LLMHosts report to the web api ([73a0e8f](https://github.com/smarter-sh/smarter/commit/73a0e8f1c3df7c024dd3c4452af2e1a4964e8b73))
* **requirements:** bump django to 6.0.11 for 7 published advisories ([9f938b6](https://github.com/smarter-sh/smarter/commit/9f938b64d59703f19c94e12e84fe9d553d729e39))

## [1.5.3](https://github.com/smarter-sh/smarter/compare/v1.5.2...v1.5.3) (2026-12-11)

### Bug Fixes

* **account:** add account and user reports to the reports api ([7a37e6b](https://github.com/smarter-sh/smarter/commit/7a37e6bc76cf79a6cf1295e7bc4a1f2319b2edad))
* **account:** answer a bad report range without the exception text ([7ab1eae](https://github.com/smarter-sh/smarter/commit/7ab1eaec5c9c4a6863ec452661a20e590f377f87))
* bump to v1.7.2 ([f736e2c](https://github.com/smarter-sh/smarter/commit/f736e2c0bd516bdb093a1e894a6b41ca7b52642c))

## [1.5.2](https://github.com/smarter-sh/smarter/compare/v1.5.1...v1.5.2) (2026-12-11)

### Bug Fixes

* bump to v1.7.1 ([492757e](https://github.com/smarter-sh/smarter/commit/492757e309228c539799ced42bae9f95a8730a0d))
* **mcpclient:** warn once when an MCPClient's refreshes keep failing ([b60fe00](https://github.com/smarter-sh/smarter/commit/b60fe00c3c47439d798f65a6ff54296fdebe8922)), closes [smarter-sh/smarter#1211](https://github.com/smarter-sh/smarter/issues/1211) [#1202](https://github.com/smarter-sh/smarter/issues/1202)
* **reports:** foot every breakdown, add Reports and CLI Activity pages ([9c3fa23](https://github.com/smarter-sh/smarter/commit/9c3fa23f2fbd7a9f9fc969068d6b0bdc23c354dc))

# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).
