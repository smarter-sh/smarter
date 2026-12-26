Class Reference
===============

The Django app ``smarter.apps.backoffice.api`` is the way in for every program that works with Smarter: the command-line
interface, the SDKs, the VS Code extension and your own software. The :doc:`Smarter API </smarter-framework/smarter-api>`
page explains how to use it, and the pages below document its code.

.. image:: /_static/resources/api.svg
   :alt: On the left: The smarter CLI, at a terminal; The SDKs, Python, Node.js and Go; VS Code, manifests in the
         editor; Your pipelines, apply on every merge. In the middle, Smarter API: Knows who is calling; Checks what
         they may do; Validates each manifest; Records every request. On the right: Applications, LLMClient,
         Interview; Models and tools, Provider, MCPClient; Rules, Guardrail, Budget; Records, journal, logs, reports.
         One OpenAPI document describes it, and every platform serves its own copy.
   :width: 100%
   :class: img-bottom-margin

.. toctree::
   :maxdepth: 2

   code/cli
   code/commands
   code/enum
   code/reports
   code/repository_apply
   code/repository_loader
   code/repository_owners
   code/repository_scripts
   code/signals
   code/urls
