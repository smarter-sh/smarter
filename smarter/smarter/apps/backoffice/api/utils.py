# pylint: disable=W0613
"""Api utils."""

import os
from typing import Optional

import yaml
from django.test import RequestFactory

from smarter.apps.backoffice.api.v1.cli.brokers import Brokers
from smarter.apps.core.account.models import User, UserProfile
from smarter.apps.core.journal.http import SmarterJournaledJsonResponse
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.common.exceptions import SmarterValueError
from smarter.lib import json, logging
from smarter.lib.manifest.broker import AbstractBroker
from smarter.lib.manifest.parsing import parse_manifest

logger = logging.getSmarterLogger(__name__)


HERE = os.path.abspath(os.path.dirname(__file__))


def loggable_manifest(manifest: Optional[str]) -> Optional[str]:
    """
    Return a manifest as a log message may show it: a Secret manifest is replaced by a placeholder.

    A Secret manifest's ``spec.config.value`` is the secret's unencrypted value.

    :param manifest: The manifest, as YAML or JSON text.
    :returns: The manifest, or a placeholder for a Secret manifest or one that isn't valid YAML.
    """
    if not manifest:
        return manifest
    try:
        documents = list(yaml.safe_load_all(manifest))
    except yaml.YAMLError:
        return f"<a manifest of {len(manifest)} characters that is not valid YAML, not logged>"
    for doc in documents:
        if isinstance(doc, dict) and doc.get("kind") == SAMKinds.SECRET.value:
            name = (doc.get("metadata") or {}).get("name")
            return f"<{SAMKinds.SECRET.value} manifest {name}, not logged>"
    return manifest


def _read_manifest_data(filespec: Optional[str], manifest: Optional[str]) -> str:
    """
    Return the manifest text to apply: the ``manifest`` argument, or else the contents of ``filespec``.

    :param filespec: A file that holds the manifest.
    :param manifest: The manifest, as YAML or JSON text, instead of a file.
    :returns: The manifest text.
    :raises SmarterValueError: If the file does not exist, or if neither gives a manifest.
    """
    data: Optional[str] = None
    if manifest:
        logger.debug("Using manifest provided in manifest argument.")
        data = manifest
    elif filespec:
        try:
            with open(filespec, encoding="utf-8") as file:
                data = file.read()
            logger.debug("Using manifest from file: %s", filespec)
        except FileNotFoundError as e:
            raise SmarterValueError(f"File not found: {filespec}") from e
    if not data:
        raise SmarterValueError("Provide either a filespec or a manifest.")
    return data


def _get_user_profile(username: Optional[str]) -> Optional[UserProfile]:
    """
    Return the UserProfile of the user who applies the manifest, logging why when there is none.

    :param username: The user's username.
    :returns: The user's profile, or None for an invalid username, a missing user, or a missing profile.
    """
    if not isinstance(username, str) or not username.strip():
        logger.error("Invalid username provided: %s", username)
        return None

    try:
        user = User.objects.get(username=username.strip())
    except User.DoesNotExist:
        logger.error("User with username '%s' does not exist.", username)
        return None

    user_profile = UserProfile.get_cached_object(user=user)
    if not isinstance(user_profile, UserProfile):
        logger.error("No UserProfile found for user '%s'.", username)
        return None
    return user_profile


def _get_broker_class(parsed_manifest: dict) -> Optional[type[AbstractBroker]]:
    """
    Return the broker class for the manifest's kind.

    :param parsed_manifest: The parsed manifest.
    :returns: The broker class, or None if the kind is missing or has no broker.
    """
    kind = parsed_manifest.get("kind")
    if not isinstance(kind, str):
        return None
    BrokerClass = Brokers.get_broker(kind)
    if BrokerClass is None or not issubclass(BrokerClass, AbstractBroker):
        return None
    return BrokerClass


def _raise_for_failed_apply(response_content: SmarterJournaledJsonResponse, data: str) -> None:
    """
    Log a successful apply, or log and raise for a broker response with a status other than 200.

    :param response_content: The broker's response.
    :param data: The manifest text that was applied.
    :raises Exception: If the response's status is not 200.
    """
    if response_content.status_code == 200:
        logger.debug("manifest applied successfully")
        return
    logger.error("manifest: %s", loggable_manifest(data))
    logger.error("response: %s", response_content.content)
    msg = f"Manifest apply failed with status code: {response_content.status_code}\nmanifest: {loggable_manifest(data)}\nresponse: {response_content.content!r}"
    # pylint: disable=W0719
    raise Exception(msg)


def _decode_response(response_content: SmarterJournaledJsonResponse) -> dict:
    """
    Decode the broker's response into a dictionary.

    :param response_content: The broker's response.
    :returns: The decoded JSON, or a dictionary that describes why it could not be decoded.
    """
    if not isinstance(response_content, (str, bytearray, bytes)):
        return {"error": "unable to decode response content"}
    try:
        response_json = json.loads(response_content)
    except json.JSONDecodeError:
        response_json = {"error": "unable to decode response content", "raw": response_content}
    return response_json


def _log_verbose_response(response_content: SmarterJournaledJsonResponse, data: str, response: str) -> None:
    """
    Log the broker's response in verbose mode, or raise if its status is not 200.

    :param response_content: The broker's response.
    :param data: The manifest text that was applied.
    :param response: The decoded response, as JSON text.
    :raises APIV1CLIViewError: If the response's status is not 200.
    """
    # pylint: disable=import-outside-toplevel
    from smarter.apps.backoffice.api.v1.cli.views.base import APIV1CLIViewError

    if response_content.status_code == 200:
        logger.debug(
            "%s",
            logging.SmarterFormattedText.text(response, logging.SmarterFormattedText.BRIGHT_GREEN),
        )
        return

    msg = f"Manifest apply failed with status code: {response_content.status_code}\nmanifest: {loggable_manifest(data)}\nresponse: {response}"
    raise APIV1CLIViewError(msg)


def apply_manifest(
    filespec: Optional[str] = None,
    manifest: Optional[str] = None,
    username: Optional[str] = None,
    verbose: bool = False,
) -> bool:
    """
    Apply a manifest as a user, with its kind's broker, in this process.

    It is what ``smarter apply`` does through the cli api, without the request: no api key, and no connection to the
    platform's own url. An earlier version posted the manifest to the cli api over HTTP, a request outside the tool
    runner and ``safe_http`` that nothing in the platform needed (ADR-038, issue #1082).

    :param filespec: A file that holds the manifest.
    :param manifest: The manifest, as YAML or JSON text, instead of a file.
    :param username: The user who applies it.
    :param verbose: Log the manifest, and the broker's response.
    :returns: True if the broker applied it; False for a missing user or profile, an unknown kind, or no response.
    :raises SmarterValueError: If neither a manifest nor a readable file is given.
    :raises Exception: If the broker answers with a status other than 200.
    """
    logger.debug(
        "called with filespec=%s, manifest=%s, username=%s, verbose=%s",
        filespec,
        loggable_manifest(manifest),
        username,
        verbose,
    )

    data = _read_manifest_data(filespec=filespec, manifest=manifest)

    user_profile = _get_user_profile(username)
    if user_profile is None:
        return False

    # Reading the cached_user property loads the profile's user into the cache.
    user_profile.cached_user  # pylint: disable=pointless-statement

    if verbose:
        logger.debug("manifest: %s", loggable_manifest(data))

    parsed_manifest = parse_manifest(data)
    factory = RequestFactory()
    fake_request = factory.post("/fake-url/", data=parsed_manifest, content_type="application/json")
    fake_request.user = user_profile.user

    BrokerClass = _get_broker_class(parsed_manifest)
    if BrokerClass is None:
        return False

    broker = BrokerClass(request=fake_request, manifest=parsed_manifest, user_profile=user_profile)
    response_content = broker.apply(request=fake_request)
    if response_content is None:
        logger.error("returned None")
        return False

    _raise_for_failed_apply(response_content, data)

    response_json = _decode_response(response_content)
    response = json.dumps(response_json) + "\n"
    if verbose:
        _log_verbose_response(response_content, data, response)
    return True
