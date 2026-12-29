# pylint: disable=C0302
"""
The fourth layer of the request mixin: which kind of LLMClient URL a request came to, and which LLMClient it names.

An LLMClient answers at several URLs, and each identifies it in a different way: by name and account number in the host,
by hashed id in the workbench's path, by id in the REST API, or by name in the CLI's API. This layer recognizes each
kind, and extracts what identifies the LLMClient, so that the code that loads the LLMClient doesn't parse URLs.

**What it provides**

- **The kind of URL**: ``is_llmclient_named_url``, ``is_llmclient_sandbox_url``, ``is_llmclient_smarter_api_url`` and
  ``is_llmclient_cli_api_url``. ``is_llmclient`` is True for any of them.
- **The LLMClient**: ``smarter_request_llmclient_id`` or ``smarter_request_llmclient_name``.
- **The account**: ``url_account_number``, for a deployed LLMClient's own host.
- **The endpoint**: ``is_config`` and the other properties that recognize one page.

**How it works**

For example, someone who isn't signed in opens ``http://example.3141-5926-5359.api.localhost:9357/config/``, the public
host of a deployed LLMClient:

1. ``is_llmclient_named_url`` is True: the host is in the environment's api domain, it contains an account number, and
   ``/config`` is one of the paths in ``NAMED_URL_PATHS``.
2. ``smarter_request_llmclient_name`` is ``'example'``, and ``url_account_number`` is ``'3141-5926-5359'``.
3. :meth:`SmarterRequestRoutesMixin.eval_llmclient_url` loads the account, and makes its administrator the request's
   user.

This layer reads only the URL. It doesn't check that the LLMClient exists, or who may use it.
"""

import re
from functools import cached_property
from typing import Optional
from urllib.parse import ParseResult

from smarter.apps.core.account.caching import get_cached_admin_user_for_account
from smarter.apps.core.account.membership import account_number_from_url
from smarter.apps.core.account.models import Account
from smarter.common.conf import smarter_settings
from smarter.common.utils import rfc1034_compliant_to_snake
from smarter.lib import logging
from smarter.lib.django.models import TimestampedModel

from .url import SmarterRequestUrlMixin
from .utils import should_log

logger = logging.getSmarterLogger(__name__, condition_func=should_log)

# Match netloc: llmclient_name.account_number.api.environment_api_domain
netloc_pattern_named_url = re.compile(
    rf"^(?P<llmclient_name>[a-zA-Z0-9\-]+)\.(?P<account_number>\d{{4}}-\d{{4}}-\d{{4}})\.api\.{re.escape(smarter_settings.environment_platform_domain)}(:\d+)?$"
)


NAMED_URL_PATHS = ("", "/config", "/prompt", "/feedback", "/transcription", "/attachments", "/jsi18n")
"""
The paths, without a trailing slash, that a deployed LLMClient's own host serves.

A request for any other path of the host is rejected by
:class:`~smarter.apps.frontoffice.llmclient.middleware.security.SmarterSecurityMiddleware`, so every path in
``smarter.urls.llmclients`` must be listed.

``/jsi18n`` is the message catalog that a browser loads for the host's endpoints page (#962). See
``smarter.urls.llmclients``.
"""


class SmarterRequestRoutesMixin(SmarterRequestUrlMixin):
    """
    The LLMClient, and the account, that a request's URL names.

    It is the fourth layer of :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin`, and isn't
    instantiated on its own. See ``SmarterRequestMixin`` for the URLs that it recognizes.

    Start with :attr:`is_llmclient`. If it is True, the request is for an LLMClient, and
    :attr:`smarter_request_llmclient_id` or :attr:`smarter_request_llmclient_name` holds what the URL says of which one:
    the id when the URL has a hashed id, and otherwise the name. If it is False, both are None.

    Reading :attr:`is_llmclient_named_url` can set the account, as a side effect.
    """

    @cached_property
    def smarter_request_llmclient_id(self) -> Optional[int]:
        """
        Return the id of the LLMClient that the URL contains.

        A hashed id in the path is decoded, e.g. ``rMTAwMDAyNwx`` in this URL::

            http://localhost:9357/workbench/llm-clients/rMTAwMDAyNwx/prompt/

        :returns: The LLMClient's id, or None if the URL isn't an LLMClient's, or identifies it by name, as a deployed
            LLMClient's own host does.
        """
        if not self.is_llmclient:
            return None

        # Search only the path: a host name such as repo-explorer is never a hashed id.
        hashed_id = None
        if self.parsed_url:
            hashed_id = TimestampedModel.find_hash(self.parsed_url.path)
        if hashed_id:
            return TimestampedModel.id_from_hashed_id(hashed_id)

        if self.is_llmclient_smarter_api_url:
            path_parts = self.url_path_parts
            if not isinstance(path_parts, list):
                return None
            if len(path_parts) <= 3:
                return None
            return int(path_parts[3])

        if self.is_llmclient_named_url:
            # can't get from LLMClient bc of circular import
            return None

        if self.is_llmclient_sandbox_url:
            return None

        return None

    @property
    def url_account_number(self) -> Optional[str]:
        """
        Return the account number that the URL contains.

        For example, this URL returns ``"3141-5926-5359"``::

            http://example.3141-5926-5359.api.localhost:9357/config

        :returns: The account number, or None if there is no request, the request is
            not qualified, or the URL has no account number.
        """
        if self._url_account_number:
            return self._url_account_number

        if not self.smarter_request:
            return None
        if not self.qualified_request:
            return None
        self._url_account_number = account_number_from_url(url=self.url)
        return self._url_account_number

    @cached_property
    def smarter_request_llmclient_name(self) -> Optional[str]:
        """
        Return the name of the LLMClient that the URL contains.

        It is the first label of a deployed LLMClient's host, the second segment of a sandbox URL's path, or the last
        segment of a CLI URL's path, converted by :meth:`_llmclient_name_from_url_part`. For example, this URL returns
        ``"example"``::

            http://example.3141-5926-5359.api.localhost:9357/config

        :returns: The name, or None if the URL isn't an LLMClient's, or is the REST API's, which identifies the
            LLMClient by id.
        """
        if not self.is_llmclient:
            return None

        # 1.) http://example-username.api.localhost:9357/config
        if self.is_llmclient_named_url and self.parsed_url is not None:
            return self._llmclient_name_from_host(self.parsed_url.netloc)

        # 2.) example: http://localhost:9357/workbench/<str:name>/config/
        if self.is_llmclient_sandbox_url:
            try:
                return self._llmclient_name_from_url_part(self.url_path_parts[1])
            # pylint: disable=broad-except
            except Exception:
                logger.error(
                    "failed to extract llmclient name from sandbox url: %s",
                    self.url,
                )

        # 3.) http://localhost:9357/api/v1/workbench/<int:llmclient_id>
        # no name. nothing to do in this case.
        if self.is_llmclient_smarter_api_url:
            return None

        # 4.) http://localhost:9357/api/v1/cli/prompt/config/<str:name>/
        #     http://localhost:9357/api/v1/cli/prompt/<str:name>/
        if self.is_llmclient_cli_api_url:
            try:
                return self._llmclient_name_from_url_part(self.url_path_parts[-1])
            # pylint: disable=broad-except
            except Exception:
                logger.error(
                    "failed to extract llmclient name from cli url: %s",
                    self.url,
                )

        return None

    @classmethod
    def _llmclient_name_from_host(cls, netloc: str) -> Optional[str]:
        """
        Convert the host of a deployed LLMClient to an LLMClient name.

        The name comes from the host's first label: ``example`` in ``example.3141-5926-5359.api.localhost:9357``.

        :param netloc: The URL's network location, its host and port. It may be empty.
        :returns: The LLMClient's name, or None if ``netloc`` is empty.
        """
        first_label = None
        if netloc:
            first_label = netloc.split(".")[0]
        return cls._llmclient_name_from_url_part(first_label)

    @staticmethod
    def _llmclient_name_from_url_part(part: Optional[str]) -> Optional[str]:
        """
        Convert a part of a URL, a host label or a path segment, to an LLMClient name.

        A hyphenated part is cut at its first hyphen, so ``example-username`` becomes ``example``.

        :param part: The part, or None.
        :returns: The LLMClient's name, or None if ``part`` is None.
        """
        name = part
        if name and "-" in name:
            name = name.split("-")[0]
        if isinstance(name, str):
            name = rfc1034_compliant_to_snake(name)
        return name

    @cached_property
    def is_config(self) -> bool:
        """
        Return True if the URL is an LLMClient's config endpoint, which Smarter Chat reads when it starts.

        Examples::

            http://localhost:9357/api/v1/cli/prompt/config/example/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/config/
            http://localhost:9357/api/v1/llm-clients/<int:llmclient_id>/config/
            http://example.3141-5926-5359.api.localhost:9357/config

        :returns: True if the URL is an LLMClient's, and ``config`` is a segment of its path.
        """
        if not self.is_llmclient:
            return False
        if not isinstance(self.url_path_parts, list):
            return False
        if "config" not in self.url_path_parts:
            return False
        return True

    @cached_property
    def is_dashboard(self) -> bool:
        """
        Return True if the URL is a dashboard page.

        :returns: True if the URL's path ends with ``/dashboard/``.
        """
        if not self.smarter_request:
            return False
        if not isinstance(self.url_path_parts, list):
            return False
        if len(self.url_path_parts) == 0:
            return False
        try:
            if self.url_path_parts[-1] != "dashboard":
                return False
            if self.parsed_url and "/dashboard/" not in self.parsed_url.path:
                return False
            return True
        except IndexError:
            return False

    @cached_property
    def is_workbench(self) -> bool:
        """
        Return True if the URL is the workbench's list page, not the page of one LLMClient.

        :returns: True if the URL's path ends with ``/workbench/``.
        """
        if not self.smarter_request:
            return False
        if not isinstance(self.url_path_parts, list):
            return False
        if len(self.url_path_parts) == 0:
            return False
        try:
            if self.url_path_parts[-1] != "workbench":
                return False
            if self.parsed_url and "/workbench/" not in self.parsed_url.path:
                return False
            return True
        except IndexError:
            return False

    @cached_property
    def is_environment_root_domain(self) -> bool:
        """
        Return True if the URL is the home page of the environment's platform.

        :returns: True if the URL's host is the environment's platform domain and its path is ``/``.
        """
        if not self.smarter_request:
            return False
        if not self.parsed_url:
            return False
        if self.parsed_url.netloc != smarter_settings.environment_platform_domain:
            return False
        if self.parsed_url.path != "/":
            return False
        return True

    @cached_property
    def is_llmclient(self) -> bool:
        """
        Return True if the URL is an LLMClient's, of any kind.

        The four kinds are checked in turn, and the first match ends the check. The order
        matters: :attr:`is_llmclient_named_url` loads the URL's account as a side effect.

        Examples::

            http://example.3141-5926-5359.api.localhost:9357/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/prompt/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/config/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/manifest/
            http://localhost:9357/api/v1/prompt/1/prompt/
            http://localhost:9357/api/v1/llm-clients/1556/prompt/
            http://localhost:9357/api/v1/cli/prompt/example/

        :returns: True if the request is qualified and its URL is a named, sandbox, REST API
            or CLI URL of an LLMClient.
        """
        if not self.qualified_request:
            return False
        if self.is_llmclient_named_url:
            return True
        if self.is_llmclient_sandbox_url:
            return True
        if self.is_llmclient_smarter_api_url:
            return True
        if self.is_llmclient_cli_api_url:
            return True
        return False

    @cached_property
    def is_smarter_api(self) -> bool:
        """
        Return True if the URL is one of Smarter's APIs, by its path or by its host.

        Examples::

            http://localhost:9357/api/v1/llm-clients/1/prompt/
            http://api.localhost:9357/

        :returns: True if ``api`` is a segment of the URL's path or a label of its host.
        """
        if not self.smarter_request:
            return False
        if not self.url:
            return False

        # Check for 'api' in path parts or in the host (netloc)
        in_path = isinstance(self.url_path_parts, list) and "api" in self.url_path_parts
        in_host = self.parsed_url and "api" in self.parsed_url.netloc.split(".")
        if in_path or in_host:
            return True

        return False

    @cached_property
    def is_llmclient_smarter_api_url(self) -> bool:
        """
        Return True if the URL is an LLMClient's endpoint in the REST API.

        The path has five segments: ``api``, ``v1``, ``llm-clients`` or ``workbench``, the LLMClient's id or hashed id,
        and ``prompt``, ``config`` or ``feedback``. Examples::

            http://localhost:9357/api/v1/llm-clients/32/config/
            http://localhost:9357/api/v1/llm-clients/1556/prompt/
            http://localhost:9357/api/v1/llm-clients/rMTAwMDAwNwx/prompt/
            http://localhost:9357/api/v1/workbench/1/prompt/

        :returns: True if the request is qualified and its path has this form.
        """
        if not self.qualified_request:
            return False
        if not self.parsed_url:
            return False

        if not isinstance(self.url_path_parts, list):
            return False
        if len(self.url_path_parts) != 5:
            return False
        if self.url_path_parts[0] != "api":
            return False
        if self.url_path_parts[1] != "v1":
            return False
        if self.url_path_parts[2] not in ["workbench", "llm-clients"]:
            return False
        if not (self.url_path_parts[3].isnumeric() or TimestampedModel.hash_regex().fullmatch(self.url_path_parts[3])):
            # expecting <int:pk> or <str:hashed_id>: ['api', 'v1', 'llm-clients', '<int:pk>', 'prompt']
            return False
        if self.url_path_parts[4] not in ["prompt", "config", "feedback"]:
            # expecting 'prompt', 'config' or 'feedback' at the end of the path_parts: ['api', 'v1', 'workbench', '<int:pk>', 'prompt']
            return False

        return True

    @cached_property
    def is_llmclient_cli_api_url(self) -> bool:
        """
        Return True if the URL is an LLMClient's endpoint in the CLI's API.

        Examples::

            http://localhost:9357/api/v1/cli/prompt/example/
            http://localhost:9357/api/v1/cli/prompt/config/example/

        :returns: True if the third and fourth segments of the path are ``cli`` and ``prompt``.
        """
        if not self.smarter_request:
            return False
        if not self.is_smarter_api:
            return False

        path_parts = self.url_path_parts
        try:
            if path_parts[2] != "cli":
                return False
            if path_parts[3] != "prompt":
                return False
        except IndexError:
            return False

        return True

    @cached_property
    def is_llmclient_named_url(self) -> bool:
        """
        Return True if the URL is a deployed LLMClient's own host.

        Examples::

            https://example.3141-5926-5359.api.example.com/
            http://example.3141-5926-5359.api.localhost:9357/
            http://example.3141-5926-5359.api.localhost:9357/config/
            http://example.3141-5926-5359.api.localhost:9357/prompt/
            http://example.3141-5926-5359.api.localhost:9357/jsi18n/

        Only the paths in :data:`NAMED_URL_PATHS` count. As a side effect, when the URL has an account number and
        ``account`` is not set, the account is loaded from the account number.

        :returns: True if the URL's host is in the environment's api domain and contains an account number.
        :raises Account.DoesNotExist: If there is no account with the URL's account number, and ``account`` is not set.
        """
        if not self.qualified_request:
            return False
        if not self.url:
            return False
        if smarter_settings.environment_api_domain not in self.url:
            return False

        # Accept only the paths that a deployed LLMClient's own host serves, with or without a
        # trailing slash. This comes before the account number, which every path of the host has.
        if isinstance(self.parsed_url, ParseResult) and self.parsed_url.path.rstrip("/") not in NAMED_URL_PATHS:
            return False

        account_number = self.url_account_number
        if account_number is not None:
            if self.account is None:
                # lazy load the account from the account number
                self.account = Account.get_cached_object(account_number=account_number)
            return True

        if isinstance(self.parsed_url, ParseResult) and netloc_pattern_named_url.match(self.parsed_url.netloc):
            return True

        return False

    @cached_property
    def is_llmclient_sandbox_url(self) -> bool:
        """
        Return True if the URL is an LLMClient's sandbox, where its developer tries it out.

        Pages of the web console's workbench::

            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/prompt/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/config/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/manifest/

        The REST API::

            http://localhost:9357/api/v1/prompt/1/prompt/

        :returns: True if the request is qualified and its URL has one of these forms.
        """
        if not self.qualified_request:
            return False
        if not self.parsed_url:
            logger.warning("url is None or not set.")
            return False

        # smarter api - http://localhost:9357/api/v1/prompt/1/prompt/
        path_parts = self.url_path_parts
        if self._is_api_prompt_sandbox_path(path_parts):
            return True

        # ---------------------------------------------------------------------
        # workbench urls: http://localhost:9357/workbench/llm-clients/<str:hashed_id>/prompt/
        # ---------------------------------------------------------------------
        hashed_id = None
        if self.parsed_url:
            hashed_id = TimestampedModel.find_hash(self.parsed_url.path)
        if hashed_id is None:
            return False

        # valid path_parts:
        #   ['workbench', 'llm-clients', '<str:hashed_id>', 'prompt']
        #   ['workbench', 'llm-clients', '<str:hashed_id>', 'config']
        if self.parsed_url.netloc != smarter_settings.environment_platform_domain:
            return False
        is_workbench_path = self._is_workbench_sandbox_path(path_parts)
        return is_workbench_path

    @staticmethod
    def _is_api_prompt_sandbox_path(path_parts: list[str]) -> bool:
        """
        Return True if a path is the REST API's sandbox prompt endpoint, for :attr:`is_llmclient_sandbox_url`.

        :param path_parts: The segments of the URL's path.
        :returns: True if they are exactly ``['api', 'v1', 'prompt', '<int:id>', 'prompt']``.
        """
        if (
            len(path_parts) == 5
            and path_parts[0] == "api"
            and path_parts[1] == "v1"
            and path_parts[2] == "prompt"
            and path_parts[3].isnumeric()
            and path_parts[4] == "prompt"
        ):
            return True
        return False

    @staticmethod
    def _is_workbench_sandbox_path(path_parts: list[str]) -> bool:
        """
        Return True if a path is a sandbox page of the web console's workbench, for :attr:`is_llmclient_sandbox_url`.

        :param path_parts: The segments of the URL's path.
        :returns: True if they are ``['workbench', 'llm-clients', '<str:hashed_id>', <page>]``,
            where ``<page>`` is ``config``, ``prompt`` or ``manifest``.
        """
        if len(path_parts) != 4:
            return False
        if path_parts[0] != "workbench":
            return False
        if path_parts[1] != "llm-clients":
            return False
        if path_parts[-1] in ["config", "prompt", "manifest"]:
            # expecting:
            #   ['workbench', '<slug>', 'prompt']
            #   ['workbench', '<slug>', 'config']
            return True

        return False

    @cached_property
    def is_default_domain(self) -> bool:
        """
        Return True if the URL is on the environment's api domain, e.g. ``alpha.api.example.com``.

        The hosts of deployed LLMClients are subdomains of it, so it is also True for them.

        :returns: True if the URL contains ``smarter_settings.environment_api_domain``.
        """
        if not self.smarter_request:
            return False
        if not self.url:
            return False
        return smarter_settings.environment_api_domain in self.url

    @cached_property
    def api_subdomain(self) -> Optional[str]:
        """
        Return the first label of the host of an LLMClient's URL.

        For example, this URL returns ``'hr'``::

            https://hr.3141-5926-5359.alpha.api.example.com/

        :returns: The label, or None if the URL is not an LLMClient's.
        """
        if not self.smarter_request:
            return None
        if not self.is_llmclient:
            return None
        if not self.parsed_url:
            return None
        return self.parsed_url.netloc.split(".")[0] or None

    def eval_llmclient_url(self) -> None:
        """
        Resolve the account and the user of a request to a deployed LLMClient's own host.

        Such a request can be anonymous, because an LLMClient can be public. The account is then loaded from the URL's
        account number, and that account's administrator becomes the user, so that the request has an owner. A caller
        who is already authenticated keeps their own user and account.

        The other kinds of LLMClient URL identify the LLMClient in the path, so nothing is done for them, nor for a
        request that isn't an LLMClient's.
        """
        if not self.is_llmclient:
            return
        if self.is_llmclient_named_url:
            # http://example.3141-5926-5359.api.localhost:9357/
            if not self.account:
                account_number = self.url_account_number
                if account_number:
                    self.account = Account.get_cached_object(account_number=account_number)  # type: ignore
            if self.account and not self.user:
                self.user = get_cached_admin_user_for_account(account=self.account)  # type: ignore
