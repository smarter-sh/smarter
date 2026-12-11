# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).

## [1.3.0](https://github.com/smarter-sh/smarter/compare/v1.2.1...v1.3.0) (2026-12-10)

### Features

- **proxy:** apply guardrails to proxied requests and answers ([4c90125](https://github.com/smarter-sh/smarter/commit/4c901253c5974ebd814a2e7d3bc1c1f8ec01952c))

### Bug Fixes

- **account:** keep this repository's test manifests out of a batch apply with a .smarterignore ([29718b1](https://github.com/smarter-sh/smarter/commit/29718b108188c81e789dae31b6b6caf7b1eedcf8)), closes [#1202](https://github.com/smarter-sh/smarter/issues/1202)
- **helm:** log the egress proxy to Loki, allow the hosts stage 1 found ([4e72caf](https://github.com/smarter-sh/smarter/commit/4e72cafcbd32dcb21302f50bf02194a61b9bc5e2))
- **provider:** call custom Provider hosts through the tool worker ([c515849](https://github.com/smarter-sh/smarter/commit/c515849d97660fc52a6dd06bae4876b2fb378c64)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085)
- **security:** throttle sensitive-file probes at rejected hosts ([58b1a30](https://github.com/smarter-sh/smarter/commit/58b1a302a407a0208923bfad06a4890a941ab643))
