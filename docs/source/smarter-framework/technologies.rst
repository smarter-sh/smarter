Technologies
================

Smarter is a `Django <https://www.djangoproject.com/>`__ application written in Python. It runs in Docker containers, on
Kubernetes in production, and AWS is the cloud that it supports. These pages explain how Smarter uses each technology that
it is built on:

- **Where it runs**: :doc:`AWS <technologies/aws>`, :doc:`Docker <technologies/docker>` and
  :doc:`Kubernetes <technologies/kubernetes>`. The rest of the platform reaches the cloud only through the
  :doc:`infrastructure services <technologies/infrastructure>`, so another cloud could be added without changing it.
- **How it is written**: :doc:`Python <technologies/python>`, with the project's coding tools, and
  :doc:`Pydantic <technologies/pydantic>`, which defines and validates every manifest.
- **What it connects to**: :doc:`email <technologies/smtp>`, through any SMTP server or Amazon SES, and
  :doc:`Tavily <technologies/tavily>`, one of the web search services that an LLM can use.
- **Proposed**: :doc:`OpenTelemetry <technologies/opentelemetry>`, a design that has not been implemented.

For how the parts fit together, see :doc:`Smarter Architecture <architecture>`.

.. toctree::
   :maxdepth: 1
   :caption: Technical Reference

   technologies/aws
   technologies/docker
   technologies/kubernetes
   technologies/opentelemetry
   technologies/python
   technologies/pydantic
   technologies/smtp
   technologies/tavily
