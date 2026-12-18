# pylint: disable=all
"""
Fill ``SAMJournal.resource_locator`` on the entries that were journaled before it existed.

- An LLMClient's prompt (thing ``LLMClient``, command ``prompt``): the LLMClient whose id, or hashed id, is in the
  request's path, ``/api/v1/llm-clients/<id>/prompt/``, or whose name is in it, ``/api/v1/cli/prompt/<name>/``, when
  only one LLMClient has that name.
- A Proxy's request (thing ``Proxy``, command ``passthrough``): the Proxy named in the request document, when only one
  Proxy has that name.

Any other entry keeps an empty locator. Only the documents' skeletons are read, without their blobs: a path and a
name are short, so they are never moved into a blob. The record locator is the model's lower-cased class name and
the row's hashed id, which every url of the web console carries, so it is computed here as
:attr:`~smarter.lib.django.models.timestamped_model.TimestampedModel.hashed_id` computes it.
"""

import base64
import json
import re
import zlib

from django.db import migrations

HASH_PREFIX = "r"
HASH_SUFFIX = "x"
HASH_FLOOR = 1000000
BATCH_SIZE = 500

LLMCLIENT_PATH = re.compile(r"/api/v1/llm-clients/(?P<id>[^/]+)/prompt/?$")
CLI_PROMPT_PATH = re.compile(r"/api/v1/cli/prompt/(?P<name>[^/]+)/?$")


def hashed_id(row_id):
    id_bytes = str(int(row_id) + HASH_FLOOR).encode()
    encoded = base64.urlsafe_b64encode(id_bytes).decode().rstrip("=")
    return f"{HASH_PREFIX}{encoded}{HASH_SUFFIX}"


def skeleton(stored):
    if not stored:
        return None
    try:
        return json.loads(zlib.decompress(bytes(stored)))
    except (zlib.error, ValueError):
        return None


def unique_ids_by_name(model):
    ids: dict = {}
    for row_id, name in model.objects.values_list("id", "name"):
        ids.setdefault(name, []).append(row_id)
    retval = {}
    for name, row_ids in ids.items():
        if len(row_ids) == 1:
            retval[name] = row_ids[0]
    return retval


def llmclient_locator(request, llmclient_ids_by_name):
    path = request.get("path")
    if not isinstance(path, str):
        return ""
    match = LLMCLIENT_PATH.search(path)
    if match:
        llmclient_id = match.group("id")
        if llmclient_id.isdigit():
            return f"llmclient-{hashed_id(llmclient_id)}"
        return f"llmclient-{llmclient_id}"
    match = CLI_PROMPT_PATH.search(path)
    if match and match.group("name") in llmclient_ids_by_name:
        return f"llmclient-{hashed_id(llmclient_ids_by_name[match.group('name')])}"
    return ""


def proxy_locator(request, proxy_ids_by_name):
    name = request.get("proxy")
    if isinstance(name, str) and name in proxy_ids_by_name:
        return f"proxy-{hashed_id(proxy_ids_by_name[name])}"
    return ""


def fill(entries, locator_of):
    SAMJournal = entries.model
    batch = []
    for entry in entries.only("key", "request_document").iterator(chunk_size=BATCH_SIZE):
        request = skeleton(entry.request_document)
        if not isinstance(request, dict):
            continue
        locator = locator_of(request)
        if not locator:
            continue
        entry.resource_locator = locator
        batch.append(entry)
        if len(batch) >= BATCH_SIZE:
            SAMJournal.objects.bulk_update(batch, ["resource_locator"])
            batch = []
    if batch:
        SAMJournal.objects.bulk_update(batch, ["resource_locator"])


def forward(apps, schema_editor):
    SAMJournal = apps.get_model("journal", "SAMJournal")
    LLMClient = apps.get_model("llmclient", "LLMClient")
    Proxy = apps.get_model("proxy", "Proxy")
    unfilled = SAMJournal.objects.filter(resource_locator="")
    llmclient_ids_by_name = unique_ids_by_name(LLMClient)
    proxy_ids_by_name = unique_ids_by_name(Proxy)
    fill(
        unfilled.filter(thing="LLMClient", command="prompt"),
        lambda request: llmclient_locator(request, llmclient_ids_by_name),
    )
    fill(
        unfilled.filter(thing="Proxy", command="passthrough"),
        lambda request: proxy_locator(request, proxy_ids_by_name),
    )


class Migration(migrations.Migration):

    dependencies = [
        ("journal", "0013_samjournal_resource_locator"),
        ("llmclient", "0018_move_custom_domain_to_customdomain_app"),
        ("proxy", "0008_proxyguardrails"),
    ]

    operations = [
        migrations.RunPython(forward, migrations.RunPython.noop),
    ]
