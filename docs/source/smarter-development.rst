Developing Smarter
==================

Smarter is open source, and these pages are for the people who work on Smarter itself: how it is built, how to contribute
a change, and the reference of its Python code. To build something on a Smarter platform, see the
:doc:`Development Framework <smarter-framework>`.

Smarter is built with Django, React, TypeScript and Pydantic, and runs on Docker and Kubernetes. Its Django apps are in
three groups, each with a guide of its own: the :doc:`front office <smarter-frontoffice>`, the
:doc:`back office <smarter-backoffice>` and the :doc:`core <smarter-core>`. The reasons behind the design are in the
:doc:`Architecture Decision Records <adr>`.

.. toctree::
   :maxdepth: 1

   smarter-framework/architecture
   smarter-framework/smarter-on-kubernetes
   smarter-framework/guides
   smarter-framework/developer-reference
   smarter-framework/technologies
   smarter-framework/getting-started
   adr
   contributors
