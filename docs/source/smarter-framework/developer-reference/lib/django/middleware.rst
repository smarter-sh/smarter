Middleware
=======================

Smarter adds middleware to Django that refuses hostile requests early, and that serves the platform's many hosts correctly.
Each class handles one concern:

- **404** throttles anonymous clients that cause too many "not found" responses, as scanners do.
- **CORS** answers cross-origin requests, from the allowed origins in Django's ``CORS_*`` settings, while the
  ``ENABLE_MIDDLEWARE_CORS`` switch is on.
- **Edge origin** refuses requests for the platform and api hosts that bypassed CloudFront and its web application firewall,
  where an environment has them.
- **JSON** turns error pages into JSON for clients that asked for JSON.
- **Security** replaces Django's ``SecurityMiddleware``, and validates each request's host against the platform's own hosts
  and those of deployed :doc:`LLMClients </smarter-resources/smarter-llmclient>`.
- **Sensitive files** blocks and throttles requests that probe for files such as ``.env``.
- **Static files** serves static files with WhiteNoise, and streams file responses under ASGI, which keeps large files out
  of memory.

.. toctree::
   :maxdepth: 1

   middleware/404
   middleware/cors
   middleware/edge-origin
   middleware/json
   middleware/security
   middleware/sensitive-files
   middleware/static-files
