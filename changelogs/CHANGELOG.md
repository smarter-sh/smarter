# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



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
