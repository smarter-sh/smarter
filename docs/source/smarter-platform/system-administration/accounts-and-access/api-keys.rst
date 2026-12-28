API Keys
========

Smarter API keys are used to authenticate and authorize access to Smarter AI resources like deployed LLMClient/Agent resources.
They are independently managed from the AI resources themselves, allowing for better security and flexibility.

Smarter API key are created on the Django knox TokenAuthentication system, a popular and well-supported authentication system for Django REST Framework.
See `smarter/apps/core/platform/api/token_authentication.py <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/core/platform/api/token_authentication.py>`_
for more details. Smarter adds a toggle to enable/disable API keys without deleting them, allowing for temporary suspension of access if needed.

Creating API Keys
-----------------

Any user may have API keys. A key lets a program do what its owner may do, in the account that it was
created in. The quickest way to create one, for an LLMClient, is the Deployment tab of its Prompt
Engineer's Workbench: you create a key there, see its secret once, and attach it to the LLMClient in the same
step. The tab also attaches an existing key, or detaches it. A platform administrator can also create
a key from the command line:

.. code-block:: bash

   python manage.py create_api_key \
    --account_number ####-####-#### \
    --username USERNAME \
    --description "This key is used for accessing the LLMClient API."

This will output the generated API key to the console. Be sure to store this key securely as it will not be shown again.

A user's API keys each have a different name, because the cli and the console find a key by its
owner and name. The key is named ``<account_number>.<username>`` (in snake_case), with a ``_2``,
``_3``, ... suffix when the user already has a key of that name. Pass ``--name`` to choose the name
yourself; the command refuses a name that the user's other keys already have.

A student, who is any user of an account that has students, has one active key in it at a time, which
``manage.py create_user`` issues and emails to them. See :ref:`Students <students>`.

Managing API Keys
-----------------

Use Django admin to view, enable/disable, or delete existing API keys.

.. _api-key-allowed-networks:

Allowed Networks
----------------

A key can be limited to the networks it is used from, so that a key that leaks is no use from
anywhere else. Its ``allowedNetworks`` is a list of CIDR ranges, IPv4 or IPv6, e.g.
``203.0.113.0/24`` for an office or ``10.8.0.0/16`` for a VPN; a single address is ``/32`` (or
``/128``). An empty list, the default, allows every address. Set it when the key is issued or
later, in the web console's API key manager, with the ``allowedNetworks`` of an
:doc:`AuthToken manifest </smarter-resources/smarter-authtoken>`, or in the api.

.. code-block:: yaml

  spec:
    configuration:
      allowedNetworks:
        - 203.0.113.0/24
        - 2001:db8::/32

A request with the key from an address outside the list is refused with ``403 Forbidden``, before
the key is used: its last use isn't updated, and the refusal is journaled with the key's id, but
not the address. This applies everywhere the key is accepted: the api, an LLMClient's chat, a
:doc:`Proxy </smarter-resources/smarter-proxy>`, and the MCPServer's staff-only endpoint.

The address is the one the platform's own proxies recorded. ``X-Forwarded-For`` is read only at the
depth of the platform's trusted proxies, ``SMARTER_PLATFORM_TRUSTED_PROXY_DEPTH``, so a client
can't claim an address by sending the header itself, and ``X-Real-IP`` and ``CF-Connecting-IP`` are
ignored. When the address can't be read, a key with networks is refused.

Smarter doesn't offer mutual TLS, client certificates, for its keys. A client's TLS connection ends at
the edge, at CloudFront, before Smarter sees the request, so a certificate would
be checked by infrastructure that knows nothing about the key, and every installation would have to
run a certificate authority for its clients. Allowed networks, with a key's scope, budget and
expiry, give most of the same protection with nothing to issue or renew.

Configuration Options
---------------------

Smarter inherits and extends `Django Knox AuthToken <https://jazzband.github.io/django-rest-knox/>`__, which itself has several configuration options
that can be set in the Django settings file.

`SMARTER_API_KEY_MAX_LIFETIME_DAYS <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/core/drf/const.py>`__ determines the maximum recommended lifetime of
an API key in days. After this period, the application will generate warnings in the logs indicating that the key is beyond its
recommended expiration.

.. code-block:: python

    # smarter/smarter/apps/core/drf/const.py. An older key still works; the token middleware logs a warning.
    SMARTER_API_KEY_MAX_LIFETIME_DAYS = 365 * 3

Extensions to the Django Know model include the following fields and methods:

.. code-block:: python

    class SmarterAuthToken(AuthToken, TimestampedModel):

        description = models.CharField(max_length=255, blank=True, null=True)
        last_used_at = models.DateTimeField(blank=True, null=True)
        is_active = models.BooleanField(default=True)
        allowed_networks = models.JSONField(default=list, blank=True)
        def allows_address(self, address):
        def activate(self):
        def deactivate(self):
        def toggle_active(self):


Using API Keys
-----------------

To use an API key, attach it to an LLMClient, in its workbench's Deployment tab, or by naming it in the
LLMClient's manifest and applying the manifest:

.. code-block:: yaml

  spec:
    apiKey: my_site_chat

An LLMClient with an active api key attached requires that key in every request, as
``Authorization: Token <api key>``. It refuses every other key, including its owner's, so ``smarter prompt``
and the SDKs must use the attached key too. In the web console, its owner can still chat with it in the
workbench, and nobody else can.

A manifest that leaves out ``apiKey`` keeps the attached key. ``apiKey: null`` detaches it, after which a
deployed LLMClient answers anyone.

Smarter Chat sends its ``apiKey`` prop, or the embed script's
``data-api-key``, that way. The Smarter API will validate the API key on each request,
which includes business rule enforcement like rate limiting, access control, and basic declarative referential integrity such as ensuring the API key belongs
to the same Account as the resource being accessed.


Smarter Chat React Component
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

API Backend: see `smarter/apps/core/account/api/token_authentication_helpers.py <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/core/account/api/token_authentication_helpers.py>`_

.. code-block:: python

  @method_decorator(login_required, name="dispatch")
  class SmarterAuthenticatedAPIView(APIView, SmarterRequestMixin):
      """
      Allows access only to authenticated users.
      """

      authentication_classes = [SmarterTokenAuthentication]


Client front-end: see `smarter-console, packages/smarter.sh-chat <https://github.com/smarter-sh/smarter-console/tree/main/packages/smarter.sh-chat>`_

.. code-block:: json

  {
      "method": "POST",
      "credentials": "include",
      "mode": "cors",
      "headers": {
          "Authorization": "Token YOUR_API_KEY_HERE",
          "Accept": "application/json",
          "Content-Type": "application/json",
          "X-CSRFToken": "q9WXqqIhYJMI3ZSBIOE18JMORBMqAHri",
          "Origin": "http://localhost:9357",
          "Cookie": "session_key=a07593ecfaecd24008ca4251096732663ac0213b8cc6bdcce4f4c043276ab0b5; debug=true;"
      },
      "body": "the request body goes here..."
  }

Smarter Command-line Interface
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

API Backend: see `smarter/apps/backoffice/api/v1/cli/views/base.py <https://github.com/smarter-sh/smarter/blob/main/smarter/smarter/apps/backoffice/api/v1/cli/views/base.py>`_

.. code-block:: python

  class CliBaseApiView(APIView, SmarterRequestMixin):
    """
    Base API view for CLI commands.
    """
    authentication_classes = (SmarterTokenAuthentication,)

Client front-end: see `https://github.com/smarter-sh/smarter-cli <https://github.com/smarter-sh/smarter-cli>`_

.. code-block:: bash

   smarter whoami --api_key YOUR_API_KEY_HERE
