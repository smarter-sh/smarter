# pylint: disable=C0302
"""
The LLMClient that a request's url names, and which kind of Smarter url it is: a deployed LLMClient's own host,.

the workbench's sandbox, the smarter api or the cli api.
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


NAMED_URL_PATHS = ("", "/config", "/prompt", "/feedback", "/jsi18n")
"""The paths, without a trailing slash, that a deployed LLMClient's own host serves.

``/jsi18n`` is the message catalog of the endpoints page that a browser sees there (issue #962).
See ``smarter.urls.llmclients``.
"""


class SmarterRequestRoutesMixin(SmarterRequestUrlMixin):
    """
    Recognize the url patterns of Smarter's LLMClients, and find the LLMClient and account that a url names.

    See :class:`~smarter.apps.core.account.mixins.request.SmarterRequestMixin` for the endpoints.
    """

    @cached_property
    def smarter_request_llmclient_id(self) -> Optional[int]:
        """
        Extract the llmclient id from the URL.

        For example, for this url the property decodes the hashed id ``rMTAwMDAyNwx`` into the
        llmclient's id::

            http://localhost:9357/workbench/llm-clients/rMTAwMDAyNwx/prompt/

        :returns: The llmclient id as an integer, or None if not found. A named url and a sandbox
            url without a hashed id return None.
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
        Extract the account number from the URL, using ``SmarterValidator.VALID_ACCOUNT_NUMBER_PATTERN``.

        For example, this url returns ``"3141-5926-5359"``::

            http://example.3141-5926-5359.api.localhost:9357/config

        :returns: The account number as a string, or None if there is no request, the request is
            not qualified, or the url has no account number.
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
        Extract the llmclient name from the URL.

        For example, this url returns ``"example"``::

            http://example.3141-5926-5359.api.localhost:9357/config

        :returns: The llmclient name as a string, or None if not found.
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
        Convert the host of a named llmclient url to an llmclient name.

        The name comes from the host's first label: ``example`` in ``example-username.api.localhost:9357``.

        :param netloc: The url's network location, its host and port. It may be empty.
        :returns: The llmclient name, or None if ``netloc`` is empty.
        """
        first_label = None
        if netloc:
            first_label = netloc.split(".")[0]
        return cls._llmclient_name_from_url_part(first_label)

    @staticmethod
    def _llmclient_name_from_url_part(part: Optional[str]) -> Optional[str]:
        """
        Convert a part of a url, a host label or a path segment, to an llmclient name.

        A hyphenated part is cut at its first hyphen, and the rest is converted from an
        RFC 1034 compliant name to snake case.

        :param part: The url part, or None.
        :returns: The llmclient name, or None if ``part`` is None.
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
        Return True if the URL resolves to a config endpoint.

        Examples::

            http://testserver/api/v1/cli/prompt/config/testc7098865f39202d5/
            http://localhost:9357/workbench/example/config/?session_key=1aeee4c1f183354247f43f80261573da921b0167c7c843b28afd3cb5ebba0d9a
            http://localhost:9357/api/v1/workbench/<int:llmclient_id>/prompt/config/
            http://example.api.localhost:9357/config

        :returns: True if the URL is an llmclient url whose path includes ``config``, otherwise False.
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
        Return True if the URL resolves to a dashboard endpoint.

        :returns: True if the URL's path ends with ``/dashboard/``, otherwise False.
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
        Return True if the URL resolves to a workbench endpoint.

        :returns: True if the URL's path ends with ``/workbench/``, otherwise False.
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
        Return True if the URL resolves to the environment root domain.

        :returns: True if the URL's host is the environment's platform domain and its path is
            ``/``, otherwise False.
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
        Return True if the URL resolves to an llmclient endpoint.

        Conditions are checked in a lazy sequence to avoid unnecessary processing. The order
        matters: :attr:`is_llmclient_named_url` loads the url's account as a side effect.

        Examples::

            http://localhost:9357/api/v1/prompt/1/prompt/
            http://localhost:9357/api/v1/cli/prompt/example/
            http://example.3141-5926-5359.api.localhost:9357/
            http://localhost:9357/api/v1/llm-clients/1556/prompt/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/prompt/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/config/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/manifest/

        :returns: True if the request is qualified and its URL is a named, sandbox, smarter api
            or cli api llmclient url, otherwise False.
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
        Return True if the URL is of the form ``http://localhost:9357/api/v1/``.

        Examples::

            path_parts: ['api', 'v1', 'llm-clients', '1', 'prompt']
            http://api.localhost:9357/

        :returns: True if ``api`` is a segment of the URL's path or a label of its host, otherwise False.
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
        Return True if the URL is a smarter api llmclient endpoint.

        These are the forms of the url::

            http://localhost:9357/api/v1/llm-clients/32/config/

            http://localhost:9357/api/v1/workbench/1/prompt/
            path_parts: ['api', 'v1', 'workbench', '<int:pk>', 'prompt']

            http://localhost:9357/api/v1/llm-clients/1556/prompt/
            path_parts: ['api', 'v1', 'llm-clients', '<int:pk>', 'prompt']

            http://localhost:9357/api/v1/llm-clients/rMTAwMDAwNwx/prompt/
            path_parts: ['api', 'v1', 'llm-clients', '<str:hashed_id>', 'prompt']

        :returns: True if the URL matches a smarter API llmclient endpoint, otherwise False.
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
        Return True if the URL is of the form ``http://localhost:9357/api/v1/cli/prompt/example/``.

        The expected path parts are::

            ['api', 'v1', 'cli', 'prompt', 'example']

        :returns: True if the URL matches the CLI llmclient API pattern, otherwise False.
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
        Return True if the url is a deployed LLMClient's own host.

        These are the forms of the url::

            https://example-username.3141-5926-5359.api.example.com/
            http://example-username.3141-5926-5359.api.localhost:9357/
            http://example-username.3141-5926-5359.api.localhost:9357/config/
            http://example-username.3141-5926-5359.api.localhost:9357/prompt/
            http://example-username.3141-5926-5359.api.localhost:9357/jsi18n/

        As a side effect, when the url has an account number and :attr:`account` is not set,
        the account is loaded from the account number.

        :returns: True if the URL matches the named llmclient pattern, otherwise False.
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
        Return True if the URL is an llmclient sandbox endpoint.

        Web console urls::

            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/prompt/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/config/
            http://localhost:9357/workbench/llm-clients/<str:hashed_id>/manifest/

        Api urls::

            http://localhost:9357/api/v1/prompt/1/prompt/

        :returns: True if the URL matches an llmclient sandbox endpoint, otherwise False.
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
        Return True if the url path is the smarter api's sandbox prompt endpoint, for :attr:`is_llmclient_sandbox_url`.

        The path parts must be exactly ``['api', 'v1', 'prompt', '<int:id>', 'prompt']``.

        :param path_parts: The url's path parts.
        :returns: True if the path matches, otherwise False.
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
        Return True if the url path is a web console workbench sandbox page, for :attr:`is_llmclient_sandbox_url`.

        :param path_parts: The url's path parts.
        :returns: True if the path parts are ``['workbench', 'llm-clients', '<str:hashed_id>', <page>]``,
            where ``<page>`` is ``config``, ``prompt`` or ``manifest``, otherwise False.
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
        Return True if the URL is on the default api domain for the environment, e.g. ``api.alpha.platform.smarter.sh``.

        :returns: True if the URL contains the environment's api domain, otherwise False.
        """
        if not self.smarter_request:
            return False
        if not self.url:
            return False
        return smarter_settings.environment_api_domain in self.url

    @cached_property
    def api_subdomain(self) -> Optional[str]:
        """
        Extract the API subdomain, the first label of the host, from an llmclient URL.

        For example, this url returns ``'hr'``::

            https://hr.3141-5926-5359.alpha.api.example.com/llm-client/

        :returns: The API subdomain, or None if the url is not an llmclient url.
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
        Resolve the account and user of a request to a deployed LLMClient's own host.

        For a named url, e.g. ``http://example.3141-5926-5359.api.localhost:9357/``, the account
        is loaded from the url's account number when :attr:`account` is not already set, and then,
        when :attr:`user` is not set, the user becomes that account's admin user.

        Other llmclient urls, the smarter api and cli api urls, need no follow up here. A request
        that is not an llmclient request is left as it is.

        :returns: None. Sets :attr:`account` and :attr:`user` as a side effect.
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
