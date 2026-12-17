# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).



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
