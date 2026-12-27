"""
The parts of the Smarter Application Manifest (SAM) that are independent of the apps.

A SAM manifest is a YAML or JSON document that declares a resource, such as an LLMClient or a Secret. This package
parses manifests, and defines their keys, their errors and the responses of the commands that process them. The Pydantic
models and the brokers, which read and write the resources, are in :mod:`smarter.apps.core.manifest`.
"""
