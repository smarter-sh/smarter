"""
Test that a cli command's journal entry names the resource that it acted on, its ``resource_locator``.

A command that acts on one named resource (``apply``, ``describe``, ``delete``, ...) names it, so that the usage
reports can say who changed which resource, and when. A command that acts on no single resource, e.g. ``get`` or
``example_manifest``, names none. See
:meth:`~smarter.apps.core.manifest.broker.abstract_broker_class.AbstractBroker.journal_resource_locator`.
"""

import os
from http import HTTPStatus
from unittest.mock import patch
from urllib.parse import urlencode

from smarter.apps.backoffice.api.v1.cli.urls import ApiV1CliReverseViews
from smarter.apps.core.journal.tasks.entries import SAMJournalEntryRecord
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.secret.manifest.brokers.secret import SAMSecret
from smarter.apps.core.secret.models import Secret
from smarter.lib import json
from smarter.lib.django.shortcuts import reverse
from smarter.lib.manifest.enum import SAMKeys
from smarter.lib.manifest.parsing import read_manifest_file

from .base_class import ApiV1CliTestBase

HERE = os.path.abspath(os.path.dirname(__file__))
NAME = "test_secret"
"""The name of the Secret in ``data/good-secret.yaml``."""


class TestCliJournalResource(ApiV1CliTestBase):
    """A Secret's cli commands, and the resource that each one's journal entry names."""

    records: list[SAMJournalEntryRecord]

    def setUp(self):
        super().setUp()
        self.records = []
        switch_patcher = patch("smarter.lib.django.waffle.switch_is_active", return_value=True)
        switch_patcher.start()
        self.addCleanup(switch_patcher.stop)
        queue_patcher = patch(
            "smarter.apps.core.journal.http.queue_journal_entry",
            side_effect=lambda record, sources=(): self.records.append(record),
        )
        queue_patcher.start()
        self.addCleanup(queue_patcher.stop)
        self.addCleanup(Secret.objects.filter(name=NAME, user_profile=self.user_profile).delete)

    def command(self, view: str, kind: bool = True, query: str = "", data=None) -> SAMJournalEntryRecord:
        """Send a cli command, and return its journal entry."""
        kwargs = {SAMKeys.KIND.value: SAMKinds.SECRET.value} if kind else None
        path = reverse(self.namespace + view, kwargs=kwargs)
        if query:
            path = f"{path}?{query}"
        self.records.clear()
        _, status = self.get_response(path=path, data=data)
        self.assertLess(status, HTTPStatus.INTERNAL_SERVER_ERROR, path)
        self.assertEqual(len(self.records), 1, path)
        return self.records[0]

    def apply(self) -> SAMJournalEntryRecord:
        """Apply the Secret's manifest."""
        manifest_data = read_manifest_file(os.path.join(HERE, "data", "good-secret.yaml"))
        manifest = SAMSecret(**manifest_data)
        manifest_json = json.loads(manifest.model_dump_json())
        # model_dump_json() masks the value, and a new Secret needs the real one.
        manifest_json["spec"]["config"]["value"] = manifest.spec.config.value
        retval = self.command(ApiV1CliReverseViews.apply, kind=False, data=manifest_json)
        return retval

    def test_commands_name_their_resource(self):
        """Apply, describe and delete name the Secret, the delete too, though the Secret is gone."""
        record = self.apply()
        secret = Secret.objects.get(name=NAME, user_profile=self.user_profile)
        locator = secret.record_locator
        self.assertEqual((record.command, record.resource_locator), ("apply", locator))
        record = self.command(ApiV1CliReverseViews.describe, query=urlencode({"name": NAME}))
        self.assertEqual((record.command, record.resource_locator), ("describe", locator))
        record = self.command(ApiV1CliReverseViews.delete, query=urlencode({"name": NAME}))
        self.assertEqual((record.command, record.resource_locator), ("delete", locator))
        self.assertFalse(Secret.objects.filter(pk=secret.pk).exists())

    def test_commands_without_a_single_resource(self):
        """A get, an example manifest, and a describe of a Secret that doesn't exist name no resource."""
        self.apply()
        record = self.command(ApiV1CliReverseViews.get)
        self.assertEqual((record.command, record.resource_locator), ("get", ""))
        record = self.command(ApiV1CliReverseViews.manifest)
        self.assertEqual((record.command, record.resource_locator), ("example_manifest", ""))
        record = self.command(ApiV1CliReverseViews.describe, query=urlencode({"name": "no_such_secret"}))
        self.assertEqual(record.resource_locator, "")
