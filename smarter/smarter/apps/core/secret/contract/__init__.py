"""
The secret app's part of the Smarter API contract: what a program may rely on when it reads Secrets.

Client libraries and scripts are written against the API's OpenAPI document. If a response changed without notice,
they would break. The models in :mod:`~smarter.apps.core.secret.contract.models` therefore define the JSON of the
responses at ``/api/v1/secrets/``. The views build their responses with them, and the OpenAPI document is generated
from them, so the two agree.

See :doc:`The API Contract </smarter-framework/smarter-api/api-contract>`.
"""
