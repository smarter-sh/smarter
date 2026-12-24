# Smarter Manifests

Manifests are yaml documents passed to the smarter api by [smarter cli](https://github.com/smarter-sh/smarter-cli). This package holds SAM's vocabulary, which needs no Django app: parsing, unknown keys, enums, exceptions, the brokers' errors and results, record locators, templates and system roles.

The SAM engine, the base Pydantic models and the abstract broker that every kind builds on, is the core app `smarter.apps.core.manifest`.
