API Reference
=============

This reference documents everything that the Node.js SDK, ``@smarter.sh/api``, exports. Every name is imported from the
package itself, e.g. ``import { Smarter, NotFoundError, Manifest } from "@smarter.sh/api"``.

- :doc:`Client <reference/client>` and :doc:`Resources <reference/resources>`: the ``Smarter`` client, and the methods that
  call the platform's api.
- :doc:`Models <reference/models>`, :doc:`Contracts <reference/contracts>` and :doc:`SAM <reference/sam>`: the data that you
  send and receive, and the manifests of each kind. A model is a Zod schema and a TypeScript type of the same name.
- :doc:`Core <reference/core>`: what the client is built on.

The pages are generated from the SDK's TSDoc comments, by its ``scripts/generate-reference.ts``
(``npm run reference``): see :doc:`Developing the SDK <development>`.

.. toctree::
   :maxdepth: 1

   reference/client
   reference/resources
   reference/models
   reference/contracts
   reference/sam
   reference/core
