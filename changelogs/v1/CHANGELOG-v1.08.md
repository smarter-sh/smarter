# Change Log

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](http://keepachangelog.com/) and this project adheres to [Semantic Versioning](http://semver.org/).

## [1.8.2](https://github.com/smarter-sh/smarter/compare/v1.8.1...v1.8.2) (2026-12-16)

### Bug Fixes

- **deploy:** sign in to Docker Hub before checking for the image ([f63b43c](https://github.com/smarter-sh/smarter/commit/f63b43c7db554d310fa282fce5d822845cf13fd7))

## [1.8.1](https://github.com/smarter-sh/smarter/compare/v1.8.0...v1.8.1) (2026-12-16)

### Bug Fixes

- **helm:** let the price checker's pricing pages through the proxy ([c45c6f9](https://github.com/smarter-sh/smarter/commit/c45c6f9a896516df2d3650accd779636337cedde)), closes [#1085](https://github.com/smarter-sh/smarter/issues/1085) [#1253](https://github.com/smarter-sh/smarter/issues/1253) [#1284](https://github.com/smarter-sh/smarter/issues/1284)
- **middleware:** throttle only probes, hold repeat probers for a day ([bfcb036](https://github.com/smarter-sh/smarter/commit/bfcb0367c7b159f4baf5fff624f9010aa10d51cf)), closes [#1280](https://github.com/smarter-sh/smarter/issues/1280) [#1091](https://github.com/smarter-sh/smarter/issues/1091) [#1279](https://github.com/smarter-sh/smarter/issues/1279) [#1282](https://github.com/smarter-sh/smarter/issues/1282)

## [1.8.0](https://github.com/smarter-sh/smarter/compare/v1.7.0...v1.8.0) (2026-12-15)

### Features

- **dashboard:** add blog, release and Slack activity widgets' apis ([352630b](https://github.com/smarter-sh/smarter/commit/352630b641ae31147226cfe54a8ae7cb32792aa6)), closes [#smarter](https://github.com/smarter-sh/smarter/issues/smarter) [#smarter](https://github.com/smarter-sh/smarter/issues/smarter)

### Bug Fixes

- **deploy:** release one image for every installation; deploy nothing ([f84c095](https://github.com/smarter-sh/smarter/commit/f84c09504a059a9a63576b3ea2cc9a3b57097059))
- **i18n:** translate new console messages, and add four docs pictures ([5dd637b](https://github.com/smarter-sh/smarter/commit/5dd637bfa7c3ded3b2854da72839535366ca9fc3))
- **proxy:** charge and report a request to its API key's account ([8f2c391](https://github.com/smarter-sh/smarter/commit/8f2c391e99e0d63fadbc71762370eab6d3b3c099))
