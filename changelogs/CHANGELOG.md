# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



## [1.5.1](https://github.com/smarter-sh/smarter/compare/v1.5.0...v1.5.1) (2026-12-11)

### Bug Fixes

* bump to v1.7.0 ([97c70b3](https://github.com/smarter-sh/smarter/commit/97c70b338ece05250773ef84134828009b858395))

## [1.5.0](https://github.com/smarter-sh/smarter/compare/v1.4.1...v1.5.0) (2026-12-11)

### Features

* **api:** add cli activity reports and name resources in cli entries ([36c2c2f](https://github.com/smarter-sh/smarter/commit/36c2c2f889e3c3ea07389ac80608a3d79dc2a899))
* **reports:** add usage reports for llmclients, api keys and tools ([5e5b3a4](https://github.com/smarter-sh/smarter/commit/5e5b3a4e9534b0ef20857db656d86615627f1c6f))

### Bug Fixes

* **provider:** attribute every call in the provider usage reports ([2807dd4](https://github.com/smarter-sh/smarter/commit/2807dd4c38ed5a71ee14ea1638f5678fe278e188))

### Performance

* cache process-invariant lookups with functools.cache ([f91b8a1](https://github.com/smarter-sh/smarter/commit/f91b8a1a171a085e7030ac303132bcb19a11ffb7))

## [1.4.1](https://github.com/smarter-sh/smarter/compare/v1.4.0...v1.4.1) (2026-12-11)

### Bug Fixes

* force a new release ([43aa7eb](https://github.com/smarter-sh/smarter/commit/43aa7ebcfeb6cffae0337b3d12d4f07f5bb498e0))

## [1.4.0](https://github.com/smarter-sh/smarter/compare/v1.3.0...v1.4.0) (2026-12-11)

### Features

* **provider:** add usage reports and a vendor billing comparison ([1c81ee7](https://github.com/smarter-sh/smarter/commit/1c81ee7d516846e179e4c7a37bab762fab205880))

## [1.3.0](https://github.com/smarter-sh/smarter/compare/v1.2.1...v1.3.0) (2026-12-10)

### Features

* **proxy:** apply guardrails to proxied requests and answers ([4c90125](https://github.com/smarter-sh/smarter/commit/4c901253c5974ebd814a2e7d3bc1c1f8ec01952c))

### Bug Fixes

* **account:** keep this repository's test manifests out of a batch apply with a .smarterignore ([29718b1](https://github.com/smarter-sh/smarter/commit/29718b108188c81e789dae31b6b6caf7b1eedcf8)), closes [#1202](https://github.com/smarter-sh/smarter/issues/1202)
* **helm:** log the egress proxy to Loki, allow the hosts stage 1 found ([4e72caf](https://github.com/smarter-sh/smarter/commit/4e72cafcbd32dcb21302f50bf02194a61b9bc5e2))
* **provider:** call custom Provider hosts through the tool worker ([c515849](https://github.com/smarter-sh/smarter/commit/c515849d97660fc52a6dd06bae4876b2fb378c64)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085)
* **security:** throttle sensitive-file probes at rejected hosts ([58b1a30](https://github.com/smarter-sh/smarter/commit/58b1a302a407a0208923bfad06a4890a941ab643))

## [1.2.1](https://github.com/smarter-sh/smarter/compare/v1.2.0...v1.2.1) (2026-12-09)

### Bug Fixes

* **dashboard:** widen recent activity scope, chart only budgets in use ([0984643](https://github.com/smarter-sh/smarter/commit/0984643d525c835cb35332cc469eb5abcf8ef620))

## [1.2.0](https://github.com/smarter-sh/smarter/compare/v1.1.0...v1.2.0) (2026-12-09)

### Features

* **proxy:** add month-end usage reports, request history and domains ([a6e27e5](https://github.com/smarter-sh/smarter/commit/a6e27e5f1a10028c86d1d14f58491afdb5893090)), closes [#1118](https://github.com/smarter-sh/smarter/issues/1118)

## [1.1.0](https://github.com/smarter-sh/smarter/compare/v1.0.22...v1.1.0) (2026-12-08)

### Features

- **drf:** resource-scoped api keys, with usage, budgets and a manager ([0d147d6](https://github.com/smarter-sh/smarter/commit/0d147d65abb51bd126b1084d5e03af98e370a1fa))
- **proxy:** add usage reports by period, user and API key ([4dab85e](https://github.com/smarter-sh/smarter/commit/4dab85e3f791bd642e8fd80c7c0dcc23f7ffe55c))
- **proxy:** journal every request that a Proxy forwards ([3539e70](https://github.com/smarter-sh/smarter/commit/3539e70eb221f8612e1a79aee6c9e318356f13e9))
- **proxy:** serve a Proxy on a custom domain ([738bb8c](https://github.com/smarter-sh/smarter/commit/738bb8c22dd353195c544a0cec8a19f57cffb36f))

### Bug Fixes

- **account:** log a manifest's client error as a warning, not an error ([9fa15da](https://github.com/smarter-sh/smarter/commit/9fa15da0b23c84ac0363be9ce7e2815b8e796d78))
- **cache:** keep cached list pages for a day ([614d9e9](https://github.com/smarter-sh/smarter/commit/614d9e989eb4e94a4d8a903dfe33a7b44edb35fc))
- **connection:** read SqlConnection TLS settings as PEM, not paths ([e9a2488](https://github.com/smarter-sh/smarter/commit/e9a24883a8cd2cee9bfdd4c279b12a97de1eee1f))
- **llmclient:** log a not-ready LLMClient at debug, not as a warning ([74d0578](https://github.com/smarter-sh/smarter/commit/74d05785e0f3450dbc8669802108468c96ccb5e0))
- **llmclient:** stop a deployment when the LLMClient was undeployed ([5549cee](https://github.com/smarter-sh/smarter/commit/5549cee950cdcfbe8815fe068e657bd28f9ce9aa))

### Refactoring

- **customdomain:** own app, with a ClusterIssuer per domain ([78e36c8](https://github.com/smarter-sh/smarter/commit/78e36c8886896a5bee84c2657a096a40b0f1faac))
- **proxy:** fold the prompt passthrough into Proxy ([a8c2e61](https://github.com/smarter-sh/smarter/commit/a8c2e616c0fcb054856b2688aa65f30912114a6d))
