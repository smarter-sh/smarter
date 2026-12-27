"""
Test the load_from_github management command, :mod:`smarter.apps.frontoffice.platform_admin.management.commands.load_from_github`.

The repository is a local temporary folder, which the patched ``clone_repo()`` copies, so nothing is fetched
from GitHub. A failure that the command reports with ``handle_completed_failure(msg=...)`` doesn't exit: it
raises a ``CommandError``, or, for a bad argument, a ``SmarterValueError``.
"""

import os
import shutil
import subprocess
import tempfile
from io import StringIO
from unittest.mock import MagicMock, patch

import yaml
from django.core.management import call_command
from django.core.management.base import CommandError

from smarter.apps.backoffice.api.repositories.loader import (
    RepositoryManifest,
    load_ignore_spec,
    yaml_error_message,
)
from smarter.apps.backoffice.api.repositories.owners import (
    OWNERS_CONFIG,
    RepositoryOwnersConfig,
)
from smarter.apps.backoffice.api.repositories.scripts import (
    SCRIPTS_CONFIG,
    SCRIPTS_FOLDER,
)
from smarter.apps.core.account.models import UserProfile
from smarter.apps.core.account.tests.mixins import TestAccountMixin
from smarter.apps.core.annotation.const import (
    SOURCE_COMMIT_ANNOTATION,
    SOURCE_PATH_ANNOTATION,
    SOURCE_REPOSITORY_ANNOTATION,
)
from smarter.apps.core.annotation.selectors import filter_by_annotations
from smarter.apps.core.platform.sam.kinds import SAMKinds
from smarter.apps.core.platform.sam.tests.flags import disabled_sam_apps
from smarter.apps.core.secret.models import Secret
from smarter.apps.frontoffice.llmclient.models import LLMClient
from smarter.apps.frontoffice.llmclient.tests.base_classes import (
    TestLLMClientQueuedTasksMixin,
)
from smarter.apps.frontoffice.platform_admin.management.commands.load_from_github import (
    Command,
)
from smarter.common.exceptions import SmarterValueError
from smarter.lib.manifest.broker import (
    SAMBrokerNotFoundError,
    SAMBrokerPermissionError,
)
from smarter.lib.manifest.template import manifest_template_values
from smarter.lib.typing import SmarterDictType

LOADER_MODULE = "smarter.apps.backoffice.api.repositories.loader"
"""Where the command's loader looks up what the tests patch: see RepositoryLoader."""
URL = "https://github.com/smarter-sh/no-such-repo"
HELM_TEMPLATE = (
    "apiVersion: apps/v1\nkind: Deployment\nspec:\n  template:\n    metadata:\n      annotations:\n"
    '        checksum/code: "{{ .Files.Get "files/bot.py" | sha256sum }}"\n'
)
"""A Helm chart's template, which isn't valid YAML until Helm renders it (issue #1137)."""
BROKEN_MANIFEST = "apiVersion: smarter.sh/v1\nkind: Secret\nmetadata:\n  name: [broken\n"
"""A Smarter manifest that isn't valid YAML."""
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def manifest(kind: str, name: str, spec: str = "  config: {}\n") -> str:
    """A minimal manifest of ``kind``, named ``name``."""
    return f"apiVersion: smarter.sh/v1\nkind: {kind}\nmetadata:\n  name: {name}\n  description: a test\n  version: 1.0.0\nspec:\n{spec}"


class TestLoadFromGithub(TestAccountMixin):
    """Test that load_from_github applies a repository's manifests, in the order of their dependencies."""

    def setUp(self):
        super().setUp()
        self.secret_name = f"test_load_from_github_{self.hash_suffix}".lower()
        self.addCleanup(Secret.objects.filter(name=self.secret_name).delete)

    def repo(self, files: dict[str, str]) -> str:
        """
        A local repository folder.

        :param files: Each file's content, by its path relative to the repository's root.
        :returns: The folder.
        """
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        for path, content in files.items():
            filespec = os.path.join(root, path)
            os.makedirs(os.path.dirname(filespec), exist_ok=True)
            with open(filespec, "w", encoding="utf-8") as f:
                f.write(content)
        return root

    def use_repo(self, root: str) -> MagicMock:
        """Make the command copy ``root`` in place of cloning the repository."""
        commit_patcher = patch.object(Command, "head_commit", return_value=COMMIT)
        commit_patcher.start()
        self.addCleanup(commit_patcher.stop)
        patcher = patch.object(
            Command, "clone_repo", side_effect=lambda local_path: shutil.copytree(root, local_path, dirs_exist_ok=True)
        )
        self.addCleanup(patcher.stop)
        return patcher.start()

    def run_command(self, *args, **kwargs) -> str:
        out = StringIO()
        call_command(
            "load_from_github",
            *args,
            url=URL,
            username=self.admin_user.username,
            stdout=out,
            stderr=out,
            **kwargs,
        )
        return out.getvalue()

    # -------------------------------------------------------------------------
    # the order of the kinds: SAMKinds.apply_order(), tested in test_enum.py
    # -------------------------------------------------------------------------
    def test_unknown_kind_is_last(self):
        item = RepositoryManifest(path="a.yaml", filespec="/a.yaml", kind="NoSuchKind", name="a", manifest={})
        self.assertEqual(item.rank, len(SAMKinds.apply_order()))
        secret = RepositoryManifest(path="s.yaml", filespec="/s.yaml", kind="Secret", name="s", manifest={})
        self.assertEqual(secret.rank, SAMKinds.apply_rank(SAMKinds.SECRET))

    # -------------------------------------------------------------------------
    # finding the manifests
    # -------------------------------------------------------------------------
    def test_find_manifests(self):
        """Test that the manifests are found in dependency order, and everything else is ignored."""
        root = self.repo(
            {
                "llm-clients/b.yaml": manifest("LLMClient", "b"),
                "plugins/sql/p.yml": manifest("SqlPlugin", "p"),
                "connections/api/c.yaml.tpl": manifest(
                    "ApiConnection", "c", "  connection:\n    baseUrl: ${environment_platform_scheme}://x\n"
                ),
                "secrets/s.yaml": manifest("Secret", "s"),
                "budgets/z.yaml": manifest("Budget", "z"),
                "README.md": "# not a manifest\n",
                "not-smarter.yaml": "apiVersion: v1\nkind: ConfigMap\n",
                "empty.yaml": "",
                ".pre-commit-config.yaml": "repos: []\n",
                ".github/dependabot.yml": manifest("Secret", "hidden"),
            }
        )
        command = Command(stdout=StringIO())
        manifests = command.find_manifests(root)
        self.assertEqual(
            [m.path for m in manifests],
            [
                "secrets/s.yaml",
                "connections/api/c.yaml.tpl",
                "plugins/sql/p.yml",
                "llm-clients/b.yaml",
                "budgets/z.yaml",
            ],
        )
        connection = manifests[1]
        self.assertEqual((connection.kind, connection.name), ("ApiConnection", "c"))
        self.assertEqual(
            connection.manifest["spec"]["connection"]["baseUrl"],
            f"{manifest_template_values()['environment_platform_scheme']}://x",
        )
        output = command.stdout.getvalue()
        self.assertIn("Skipped not-smarter.yaml", output)
        self.assertIn("Skipped empty.yaml", output)
        self.assertNotIn("dependabot", output)

    def test_an_llmclient_comes_after_the_llmclients_that_it_asks(self):
        """
        Test that an LLMClient is applied after the LLMClients that its agents list, however their files sort.

        a asks b, which asks c; d asks an LLMClient of another repository; e and f ask each other.
        """

        def asks(*names: str) -> str:
            entries = "".join(f"        - name: {name}\n" for name in names)
            return f"  config:\n    agents:\n      llmClients:\n{entries}"

        root = self.repo(
            {
                "llm-clients/a.yaml": manifest("LLMClient", "a", asks("b")),
                "llm-clients/b.yaml": manifest("LLMClient", "b", asks("c")),
                "llm-clients/c.yaml": manifest("LLMClient", "c"),
                "llm-clients/d.yaml": manifest("LLMClient", "d", asks("elsewhere")),
                "llm-clients/e.yaml": manifest("LLMClient", "e", asks("f")),
                "llm-clients/f.yaml": manifest("LLMClient", "f", asks("e")),
                "secrets/s.yaml": manifest("Secret", "s"),
            }
        )
        command = Command(stdout=StringIO())
        manifests = command.find_manifests(root)
        self.assertEqual(
            [m.path for m in manifests],
            [
                "secrets/s.yaml",
                "llm-clients/c.yaml",
                "llm-clients/d.yaml",
                "llm-clients/b.yaml",
                "llm-clients/f.yaml",
                "llm-clients/a.yaml",
                "llm-clients/e.yaml",
            ],
        )
        self.assertEqual(command.agent_depths["llm-clients/a.yaml"], 2)
        self.assertEqual(manifests[5].asks, ["b"])
        self.assertEqual(manifests[0].asks, [])

    def test_asks_reads_only_a_well_formed_agents_list(self):
        """Test that a manifest whose agents aren't shaped as expected asks nobody, and is left to its apply."""
        shapes: list[SmarterDictType] = [
            {},
            {"spec": []},
            {"spec": {"config": []}},
            {"spec": {"config": {"agents": []}}},
            {"spec": {"config": {"agents": {"llmClients": {}}}}},
            {"spec": {"config": {"agents": {"llmClients": ["b", {"name": 3}]}}}},
        ]
        for shape in shapes:
            with self.subTest(shape=shape):
                item = RepositoryManifest(path="a.yaml", filespec="/a.yaml", kind="LLMClient", name="a", manifest=shape)
                self.assertEqual(item.asks, [])

    def test_a_file_that_is_not_valid_yaml_is_skipped(self):
        """Test that a Helm template or a multi-document file is skipped, and the manifests next to it are found."""
        root = self.repo(
            {
                "helm/templates/deployment.yaml": HELM_TEMPLATE,
                "k8s/all.yaml": "apiVersion: v1\nkind: ConfigMap\n---\napiVersion: v1\nkind: Service\n",
                "secrets/s.yaml": manifest("Secret", "s"),
            }
        )
        command = Command(stdout=StringIO())
        manifests = command.find_manifests(root)
        self.assertEqual([m.path for m in manifests], ["secrets/s.yaml"])
        self.assertIsNone(manifests[0].error)
        output = command.stdout.getvalue()
        self.assertIn("Skipped helm/templates/deployment.yaml: it is not valid YAML, nor a Smarter manifest.", output)
        self.assertIn("Skipped k8s/all.yaml: it is not valid YAML, nor a Smarter manifest.", output)

    def test_a_smarter_manifest_that_is_not_valid_yaml_is_found_with_its_error(self):
        root = self.repo(
            {
                "secrets/broken.yaml": BROKEN_MANIFEST,
                "secrets/two.yaml": manifest("Secret", "a") + "---\n" + manifest("Secret", "b"),
            }
        )
        manifests = Command(stdout=StringIO()).find_manifests(root)
        self.assertEqual([m.path for m in manifests], ["secrets/broken.yaml", "secrets/two.yaml"])
        broken, two = manifests
        self.assertEqual((broken.kind, broken.name, broken.manifest), ("Secret", "", {}))
        self.assertTrue(str(broken.error).startswith("It is not valid YAML: line 5, column 1: "), broken.error)
        self.assertIn("expected a single document in the stream", str(two.error))

    def test_a_broken_manifest_without_a_kind_line(self):
        root = self.repo({"broken.yaml": '  apiVersion: "smarter.sh/v1"\nkind: [\n'})
        manifests = Command(stdout=StringIO()).find_manifests(root)
        self.assertEqual([(m.path, m.kind) for m in manifests], [("broken.yaml", "")])
        self.assertEqual(manifests[0].rank, len(SAMKinds.apply_order()))

    def test_yaml_error_message(self):
        with self.assertRaises(yaml.YAMLError) as context:
            yaml.safe_load(HELM_TEMPLATE)
        message = yaml_error_message(context.exception)
        self.assertEqual(
            message,
            "line 7, column 40: while parsing a block mapping, expected <block end>, but found '<scalar>'",
        )
        self.assertNotIn("\n", message)
        no_mark = yaml.MarkedYAMLError(problem="bad")
        self.assertEqual(yaml_error_message(no_mark), "bad")
        self.assertEqual(yaml_error_message(yaml.MarkedYAMLError()), "it can't be parsed")
        self.assertEqual(yaml_error_message(yaml.YAMLError("two\n  lines")), "two lines")

    # -------------------------------------------------------------------------
    # applying
    # -------------------------------------------------------------------------
    def test_applies_a_manifest(self):
        """Test that a manifest is really applied, as the user, and that applying it again updates it."""
        self.use_repo(self.repo({"secrets/s.yaml": manifest("Secret", self.secret_name, "  config:\n    value: x\n")}))
        output = self.run_command()
        self.assertIn(f"Applied Secret {self.secret_name}, from secrets/s.yaml.", output)
        self.assertIn("Applied the 1 manifests", output)
        self.assertTrue(Secret.objects.filter(name=self.secret_name, user_profile=self.user_profile).exists())
        self.run_command()
        self.assertEqual(Secret.objects.filter(name=self.secret_name).count(), 1)

    def test_a_disabled_kind_is_skipped(self):
        """Test that a manifest of a disabled SAM app's kind is skipped, and isn't a failure."""
        self.use_repo(self.repo({"secrets/s.yaml": manifest("Secret", self.secret_name, "  config:\n    value: x\n")}))
        with disabled_sam_apps("app_secret_enable"):
            output = self.run_command()
        self.assertIn("Skipped secrets/s.yaml: Secret manifests are disabled on this platform.", output)
        self.assertFalse(Secret.objects.filter(name=self.secret_name).exists())

    # -------------------------------------------------------------------------
    # source annotations
    # -------------------------------------------------------------------------
    def test_annotates_where_a_resource_came_from(self):
        """Test that an applied resource keeps its own annotations, gains its source, and can be selected by it."""
        spec = "  config:\n    value: x\n"
        text = manifest("Secret", self.secret_name, spec).replace(
            "  version: 1.0.0\n", "  version: 1.0.0\n  annotations:\n    acme.com/crm/account-id: A-10042\n"
        )
        self.use_repo(self.repo({"secrets/s.yaml": text}))
        self.run_command()
        secret = Secret.objects.get(name=self.secret_name, user_profile=self.user_profile)
        self.assertEqual(
            secret.annotations,
            {
                "acme.com/crm/account-id": "A-10042",
                SOURCE_REPOSITORY_ANNOTATION: URL,
                SOURCE_PATH_ANNOTATION: "secrets/s.yaml",
                SOURCE_COMMIT_ANNOTATION: COMMIT,
            },
        )
        selected = filter_by_annotations(Secret.objects.all(), f"{SOURCE_REPOSITORY_ANNOTATION}={URL}")
        self.assertIn(secret, selected)
        unsourced = filter_by_annotations(Secret.objects.filter(pk=secret.pk), f"!{SOURCE_REPOSITORY_ANNOTATION}")
        self.assertFalse(unsourced.exists())

    def test_add_source_annotations(self):
        command = Command()
        command.url = URL + ".git/"
        command.commit = COMMIT
        legacy = {"metadata": {"name": "a", "annotations": [{"acme.com/x": "1"}]}}
        stamped = command.add_source_annotations(legacy, "a.yaml")
        self.assertEqual(
            stamped["metadata"]["annotations"],
            {
                "acme.com/x": "1",
                SOURCE_REPOSITORY_ANNOTATION: URL,
                SOURCE_PATH_ANNOTATION: "a.yaml",
                SOURCE_COMMIT_ANNOTATION: COMMIT,
            },
        )
        self.assertEqual(legacy["metadata"]["annotations"], [{"acme.com/x": "1"}], "the original is not changed")

    def test_a_source_annotation_in_the_manifest_is_replaced(self):
        command = Command()
        command.url = URL
        stamped = command.add_source_annotations(
            {"metadata": {"annotations": {SOURCE_PATH_ANNOTATION: "elsewhere.yaml"}}}, "a.yaml"
        )
        self.assertEqual(
            stamped["metadata"]["annotations"], {SOURCE_PATH_ANNOTATION: "a.yaml", SOURCE_REPOSITORY_ANNOTATION: URL}
        )

    def test_a_manifest_without_metadata_or_with_invalid_annotations_is_unchanged(self):
        command = Command()
        command.url = URL
        self.assertEqual(command.add_source_annotations({"kind": "Secret"}, "a.yaml"), {"kind": "Secret"})
        invalid = {"metadata": {"annotations": {"Not A Key": "x"}}}
        self.assertEqual(command.add_source_annotations(invalid, "a.yaml"), invalid)

    def test_head_commit(self):
        command = Command()
        command.url = URL
        with patch(f"{LOADER_MODULE}.subprocess.run", return_value=MagicMock(stdout=f"{COMMIT}\n")) as run:
            self.assertEqual(command.head_commit("/a/folder"), COMMIT)
        self.assertEqual(run.call_args.args[0], ["git", "-C", "/a/folder", "rev-parse", "HEAD"])
        with patch(f"{LOADER_MODULE}.subprocess.run", side_effect=subprocess.CalledProcessError(128, "git")):
            self.assertIsNone(command.head_commit("/a/folder"))
        with patch(f"{LOADER_MODULE}.subprocess.run", return_value=MagicMock(stdout="")):
            self.assertIsNone(command.head_commit("/a/folder"))

    def test_head_commit_of_a_real_clone(self):
        """Test git itself, on a local repository with one commit."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        git = ["git", "-C", root, "-c", "user.name=test", "-c", "user.email=test@example.com"]
        subprocess.run(["git", "init", "--quiet", root], check=True)
        subprocess.run([*git, "commit", "--quiet", "--allow-empty", "-m", "test"], check=True)
        expected = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout
        command = Command()
        command.url = URL
        self.assertEqual(command.head_commit(root), expected.strip())

    def test_applies_in_dependency_order(self):
        self.use_repo(
            self.repo(
                {
                    "a/plugin.yaml": manifest("SqlPlugin", "p"),
                    "b/connection.yaml": manifest("SqlConnection", "c"),
                    "c/secret.yaml": manifest("Secret", "s"),
                }
            )
        )
        with patch.object(Command, "apply", return_value=None) as apply:
            self.run_command()
        self.assertEqual(
            [os.path.basename(call.args[0]) for call in apply.call_args_list],
            ["secret.yaml", "connection.yaml", "plugin.yaml"],
        )

    def test_excluded_kind_is_skipped(self):
        self.use_repo(self.repo({"secrets/s.yaml": manifest("Secret", "s"), "budgets/b.yaml": manifest("Budget", "b")}))
        with patch.object(Command, "apply", return_value=None) as apply:
            output = self.run_command(exclude_kind=["Budget"])
        self.assertEqual([os.path.basename(call.args[0]) for call in apply.call_args_list], ["s.yaml"])
        self.assertIn("Skipped budgets/b.yaml: Budget is excluded.", output)

    def test_included_kinds_only(self):
        """Test that --include_kind applies only the manifests of those kinds, in dependency order."""
        self.use_repo(
            self.repo(
                {
                    "secrets/s.yaml": manifest("Secret", "s"),
                    "plugins/static/p.yaml": manifest("Plugin", "p"),
                    "llm-clients/c.yaml": manifest("LLMClient", "c"),
                }
            )
        )
        with (
            patch.object(Command, "missing_extensions", return_value=[]),
            patch.object(Command, "keep_deployed", side_effect=lambda m, u: m),
            patch.object(Command, "apply", return_value=None) as apply,
        ):
            output = self.run_command(include_kind=["LLMClient", "StaticPlugin"], verbose=True)
        self.assertEqual([os.path.basename(call.args[0]) for call in apply.call_args_list], ["p.yaml", "c.yaml"])
        self.assertIn("Skipped secrets/s.yaml: Secret is not included.", output)
        self.assertIn("Applied the 2 manifests", output)

    def test_no_manifest_of_the_included_kinds_fails(self):
        self.use_repo(self.repo({"secrets/s.yaml": manifest("Secret", "s")}))
        with self.assertRaisesRegex(CommandError, "holds no Smarter manifest of the kinds LLMClient"):
            self.run_command(include_kind=["LLMClient"])

    def test_existing_detached_budget_is_left_as_it_is(self):
        """Test that a Budget that lists no resources is applied only if it doesn't exist, and one that lists resources always is."""
        self.use_repo(
            self.repo(
                {
                    "budgets/detached.yaml": manifest("Budget", "detached", "  config: {}\n  resources: []\n"),
                    "budgets/attached.yaml": manifest(
                        "Budget", "attached", "  config: {}\n  resources:\n    - kind: Provider\n      name: openai\n"
                    ),
                }
            )
        )
        with patch(f"{LOADER_MODULE}.Budget") as budget, patch.object(Command, "apply", return_value=None) as apply:
            budget.objects.filter.return_value.exists.return_value = True
            output = self.run_command()
            self.assertEqual([os.path.basename(c.args[0]) for c in apply.call_args_list], ["attached.yaml"])
            self.assertIn(
                "Kept Budget detached as it is (budgets/detached.yaml): applying its manifest, which attaches it to "
                "nothing, would detach the resources attached to it since it was created.",
                output,
            )
            budget.objects.filter.assert_called_once_with(name="detached")
            apply.reset_mock()
            budget.objects.filter.return_value.exists.return_value = False
            self.run_command()
        self.assertEqual(
            sorted(os.path.basename(c.args[0]) for c in apply.call_args_list), ["attached.yaml", "detached.yaml"]
        )

    def test_failures_are_reported_after_the_others_are_applied(self):
        self.use_repo(self.repo({"a.yaml": manifest("Secret", "a"), "b.yaml": manifest("Secret", "b")}))
        with patch.object(Command, "apply", side_effect=["a.yaml: ValueError: boom", None]) as apply:
            with self.assertRaisesRegex(CommandError, r"1 of the 2 manifests .* failed:\na.yaml: a.yaml: ValueError"):
                self.run_command()
        self.assertEqual(apply.call_count, 2)

    def test_a_file_that_is_not_valid_yaml_does_not_stop_the_others(self):
        """Test that a Helm template is skipped, and a broken manifest fails, with its path, after the rest are applied."""
        self.use_repo(
            self.repo(
                {
                    "helm/templates/deployment.yaml": HELM_TEMPLATE,
                    "secrets/broken.yaml": BROKEN_MANIFEST,
                    "secrets/s.yaml": manifest("Secret", self.secret_name, "  config:\n    value: x\n"),
                }
            )
        )
        with self.assertRaisesRegex(
            CommandError, r"1 of the 2 manifests .* failed:\nsecrets/broken.yaml: It is not valid YAML: line 5"
        ):
            self.run_command()
        self.assertTrue(Secret.objects.filter(name=self.secret_name, user_profile=self.user_profile).exists())

    def test_a_repository_without_manifests_fails(self):
        self.use_repo(self.repo({"README.md": "# nothing here\n"}))
        with self.assertRaisesRegex(CommandError, "holds no Smarter manifest"):
            self.run_command()

    def test_llmclient_keeps_deployed_and_may_be_deployed(self):
        """Test that an LLMClient keeps its deployed value, and that --deploy deploys it."""
        self.use_repo(self.repo({"llm-clients/c.yaml": manifest("LLMClient", "c")}))
        kept = {"kind": "LLMClient", "metadata": {"name": "c"}, "spec": {"config": {"prompt": {"deployed": True}}}}
        with (
            patch.object(Command, "missing_extensions", return_value=[]),
            patch.object(Command, "keep_deployed", return_value=kept) as keep_deployed,
            patch.object(Command, "deploy_llmclient", return_value=True) as deploy_llmclient,
            patch.object(Command, "apply", return_value=None) as apply,
        ):
            self.run_command()
            deploy_llmclient.assert_not_called()
            self.run_command(deploy=True)
        self.assertEqual(keep_deployed.call_args.args[1], self.user_profile)
        self.assertIn('"deployed": true', apply.call_args.kwargs["manifest"])
        deploy_llmclient.assert_called_once_with("c", self.user_profile)

    def test_staff_only_llmclient_is_not_copied_into_another_account(self):
        """A staff-only LLMClient belongs to the Smarter account: another account doesn't get a copy."""
        spec = "  config:\n    prompt:\n      staffOnly: true\n"
        self.use_repo(self.repo({"llm-clients/c.yaml": manifest("LLMClient", "c", spec)}))
        with (
            patch.object(Command, "missing_extensions", return_value=[]),
            patch.object(Command, "apply", return_value=None) as apply,
        ):
            output = self.run_command(deploy=True)
        apply.assert_not_called()
        self.assertIn("a staff-only LLMClient belongs to the Smarter account only", output)

    def test_staff_only_llmclient_is_applied_to_the_smarter_account_and_not_deployed(self):
        spec = "  config:\n    prompt:\n      staffOnly: true\n"
        self.use_repo(self.repo({"llm-clients/c.yaml": manifest("LLMClient", "c", spec)}))
        with (
            patch(f"{LOADER_MODULE}.smarter_cached_objects", MagicMock(smarter_account=self.account)),
            patch.object(Command, "missing_extensions", return_value=[]),
            patch.object(Command, "deploy_llmclient", return_value=True) as deploy_llmclient,
            patch.object(Command, "apply", return_value=None) as apply,
        ):
            output = self.run_command(deploy=True)
        apply.assert_called_once()
        deploy_llmclient.assert_not_called()
        self.assertIn("Did not deploy LLMClient c: it is staff-only.", output)

    def test_is_staff_only(self):
        cases: list[tuple[SmarterDictType, bool]] = [
            ({}, False),
            ({"spec": None}, False),
            ({"spec": {"config": {"prompt": {"staffOnly": False}}}}, False),
            ({"spec": {"config": {"prompt": {"staffOnly": "true"}}}}, False),
            ({"spec": {"config": {"prompt": {"staffOnly": True}}}}, True),
        ]
        for value, expected in cases:
            with self.subTest(value=value):
                self.assertEqual(Command.is_staff_only(value), expected)

    def test_llmclient_that_fails_to_deploy_is_a_failure(self):
        self.use_repo(self.repo({"llm-clients/c.yaml": manifest("LLMClient", "c")}))
        with (
            patch.object(Command, "missing_extensions", return_value=[]),
            patch.object(Command, "deploy_llmclient", return_value=False),
            patch.object(Command, "apply", return_value=None),
        ):
            with self.assertRaisesRegex(CommandError, "LLMClient c failed to deploy"):
                self.run_command(deploy=True)

    def test_llmclient_that_needs_a_missing_extension_is_skipped(self):
        self.use_repo(self.repo({"llm-clients/c.yaml": manifest("LLMClient", "c")}))
        with (
            patch.object(Command, "missing_extensions", return_value=["weather"]),
            patch.object(Command, "apply", return_value=None) as apply,
        ):
            output = self.run_command()
        apply.assert_not_called()
        self.assertIn("needs extensions that are not installed: weather", output)

    # -------------------------------------------------------------------------
    # the scripts. The scheme itself is tested in test_repository_scripts.py.
    # -------------------------------------------------------------------------
    def scripts_repo(self, config: str, scripts: dict[str, str]) -> str:
        """
        A local repository with one Secret manifest, and a scripts folder whose scripts are executable.

        :param config: The content of scripts/scripts.yaml.
        :param scripts: Each script's content, by its file name in the scripts folder.
        :returns: The folder.
        """
        root = self.repo({f"{SCRIPTS_FOLDER}/{SCRIPTS_CONFIG}": config, "secrets/s.yaml": manifest("Secret", "s")})
        for name, content in scripts.items():
            filespec = os.path.join(root, SCRIPTS_FOLDER, name)
            with open(filespec, "w", encoding="utf-8") as f:
                f.write(content)
            os.chmod(filespec, 0o755)  # nosec B103
        return root

    def test_scripts_folder_is_ignored_by_smarterignore(self):
        """Test that the scripts folder is like any other unless .smarterignore lists it, as /scripts/ does."""
        files = {
            f"{SCRIPTS_FOLDER}/s.yaml": manifest("Secret", "in_scripts"),
            "plugins/scripts/p.yaml": manifest("SqlPlugin", "nested"),
        }
        root = self.repo(files)
        paths = [m.path for m in Command(stdout=StringIO()).find_manifests(root)]
        self.assertEqual(paths, [f"{SCRIPTS_FOLDER}/s.yaml", "plugins/scripts/p.yaml"])
        root = self.repo({**files, ".smarterignore": f"/{SCRIPTS_FOLDER}/\n"})
        self.assertEqual([m.path for m in Command(stdout=StringIO()).find_manifests(root)], ["plugins/scripts/p.yaml"])

    def test_smarterignore(self):
        """Test that the files that .smarterignore lists, with gitignore's patterns, are not applied."""
        ignore = "# the tutorials' readers build these\n/tutorials/\n*.example.yaml\n!keep.example.yaml\n"
        root = self.repo(
            {
                ".smarterignore": ignore,
                "tutorials/first-ai-application/part-1/course-advisor.yaml": manifest("LLMClient", "course_advisor"),
                "plugins/tutorials/p.yaml": manifest("SqlPlugin", "nested"),
                "secrets/s.yaml": manifest("Secret", "s"),
                "secrets/s.example.yaml": manifest("Secret", "example"),
                "secrets/keep.example.yaml": manifest("Secret", "kept"),
            }
        )
        out = StringIO()
        paths = [m.path for m in Command(stdout=out).find_manifests(root)]
        self.assertEqual(paths, ["secrets/keep.example.yaml", "secrets/s.yaml", "plugins/tutorials/p.yaml"])
        self.assertIn("Ignored 2 files that the repository's .smarterignore lists.", out.getvalue())

    def test_no_smarterignore(self):
        """Test that a repository without a .smarterignore has every manifest applied."""
        root = self.repo({"tutorials/t.yaml": manifest("Secret", "t")})
        self.assertIsNone(load_ignore_spec(root))
        self.assertEqual([m.path for m in Command(stdout=StringIO()).find_manifests(root)], ["tutorials/t.yaml"])

    def test_scripts_run_before_and_after_the_manifests(self):
        """Test that --run_scripts runs the pre scripts, then applies the manifests, then runs the post scripts."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        log = os.path.join(folder, "log")
        self.use_repo(
            self.scripts_repo(
                "scripts:\n  - {path: after.sh, stage: post}\n  - {path: before.sh, stage: pre, args: [one]}\n",
                {
                    "before.sh": f'#!/bin/sh\necho "pre $1 $SMARTER_USERNAME" >> {log}\necho made it\n',
                    "after.sh": f"#!/bin/sh\necho post >> {log}\n",
                },
            )
        )

        def apply(*args, **kwargs):
            with open(log, "a", encoding="utf-8") as f:
                f.write("apply\n")

        with patch.object(Command, "apply", side_effect=apply):
            output = self.run_command(run_scripts=True)
        with open(log, encoding="utf-8") as f:
            self.assertEqual(f.read().splitlines(), [f"pre one {self.admin_user.username}", "apply", "post"])
        self.assertNotIn("made it", output)  # run_script() logs it, rather than the command repeating it
        self.assertIn(f"Ran the pre script {SCRIPTS_FOLDER}/before.sh.", output)
        self.assertIn(f"Ran the post script {SCRIPTS_FOLDER}/after.sh.", output)

    def test_scripts_are_opt_in(self):
        """Test that without --run_scripts no script runs, and the command says so."""
        self.use_repo(self.scripts_repo("scripts:\n  - {path: x.sh, stage: pre}\n", {"x.sh": "#!/bin/sh\nexit 1\n"}))
        with patch(f"{LOADER_MODULE}.run_script") as run_script, patch.object(Command, "apply", return_value=None):
            output = self.run_command()
        run_script.assert_not_called()
        self.assertIn(f"Skipped the scripts of {SCRIPTS_FOLDER}/{SCRIPTS_CONFIG}: --run_scripts is not set.", output)

    def test_a_failing_script_fails_the_command_after_the_rest(self):
        """Test that a failing script doesn't stop the manifests or the other scripts, and fails the command at the end."""
        self.use_repo(
            self.scripts_repo(
                "scripts:\n  - {path: bad.sh, stage: pre}\n  - {path: good.sh, stage: post}\n",
                {"bad.sh": "#!/bin/sh\necho broken >&2\nexit 3\n", "good.sh": "#!/bin/sh\necho fine\n"},
            )
        )
        out = StringIO()
        with patch.object(Command, "apply", return_value=None) as apply:
            with self.assertRaisesRegex(
                CommandError,
                f"1 of the scripts of {URL} failed:\n{SCRIPTS_FOLDER}/bad.sh: failed with exit code 3: broken",
            ):
                call_command(
                    "load_from_github", url=URL, username=self.admin_user.username, run_scripts=True, stdout=out
                )
        apply.assert_called_once()
        self.assertIn(f"Ran the post script {SCRIPTS_FOLDER}/good.sh.", out.getvalue())

    def test_an_invalid_scripts_config_fails_before_anything_runs(self):
        self.use_repo(self.scripts_repo("scripts:\n  - {path: x.sh, stage: sometime}\n", {"x.sh": "#!/bin/sh\n"}))
        with patch.object(Command, "apply", return_value=None) as apply:
            with self.assertRaisesRegex(CommandError, f"{SCRIPTS_FOLDER}/{SCRIPTS_CONFIG} is not valid"):
                self.run_command(run_scripts=True)
        apply.assert_not_called()

    # -------------------------------------------------------------------------
    # cloning
    # -------------------------------------------------------------------------
    def test_clone_repo(self):
        command = Command()
        command.url = URL
        with patch(f"{LOADER_MODULE}.subprocess.call", return_value=0) as call:
            command.clone_repo("/a/folder")
        self.assertEqual(call.call_args.args[0], ["git", "clone", "--depth", "1", "--quiet", URL, "/a/folder"])
        with patch(f"{LOADER_MODULE}.subprocess.call", return_value=128):
            with self.assertRaises(subprocess.CalledProcessError):
                command.clone_repo("/a/folder")

    def test_failed_clone_fails_and_removes_the_clone(self):
        folders = []

        def clone(local_path):
            folders.append(local_path)
            raise subprocess.CalledProcessError(returncode=128, cmd="git clone")

        with patch.object(Command, "clone_repo", side_effect=clone):
            with self.assertRaisesRegex(CommandError, f"Failed to load {URL}"):
                self.run_command()
        self.assertFalse(os.path.exists(folders[0]))

    # -------------------------------------------------------------------------
    # arguments
    # -------------------------------------------------------------------------
    def test_url_is_required(self):
        with self.assertRaises(SmarterValueError):
            _ = Command().url
        with self.assertRaises(SmarterValueError):
            call_command("load_from_github", username=self.admin_user.username, stdout=StringIO())

    def test_owner(self):
        """Test that the owner is the user, or else the account's admin, and that one of them is required."""
        command = Command()
        self.assertEqual(command.get_user_profile(None, self.admin_user.username), self.user_profile)
        self.assertEqual(command.get_user_profile(self.account.account_number, None).user, self.admin_user)
        for account_number, username in ((None, None), (None, "no_such_user_x"), ("9999-9999-9999", None)):
            with self.subTest(account_number=account_number, username=username):
                with self.assertRaises(SmarterValueError):
                    command.get_user_profile(account_number, username)

    def test_owner_in_one_of_several_accounts(self):
        """Test that a user with several accounts owns the resources as their profile in the account given."""
        # pylint: disable=import-outside-toplevel
        from smarter.apps.core.account.tests.factories import mortal_user_factory

        other_user, other_account, _ = mortal_user_factory()
        self.addCleanup(other_account.delete)
        self.addCleanup(other_user.delete)
        other_profile = UserProfile.objects.create(
            user=self.admin_user, account=other_account, name=f"{self.admin_user.username}_other"
        )
        # the newest profile is the admin's default: the rest of the class needs theirs in this class's account.
        self.addCleanup(UserProfile.objects.filter(pk=other_profile.pk).delete)
        command = Command()
        self.assertEqual(
            command.get_user_profile(other_account.account_number, self.admin_user.username), other_profile
        )
        self.assertEqual(
            command.get_user_profile(self.account.account_number, self.admin_user.username), self.user_profile
        )
        with self.assertRaisesRegex(SmarterValueError, "does not belong to account"):
            command.get_user_profile(other_account.account_number, self.non_admin_user.username)

    # -------------------------------------------------------------------------
    # owners.yaml: who applies each folder's manifests
    # -------------------------------------------------------------------------
    def owned_repo(self, owner_username: str, account_number: str) -> str:
        """A repository with a Secret in an owned folder, and owners.yaml, which names its owner."""
        owners = f'owners:\n  - path: departments/hr\n    username: {owner_username}\n    accountNumber: "{account_number}"\n'
        secret = manifest("Secret", self.secret_name, "  config:\n    value: x\n")
        return self.repo({OWNERS_CONFIG: owners, "departments/hr/secret.yaml": secret})

    def as_smarter_account(self) -> None:
        """Make this test's account the platform's Smarter account, where owned folders are applied."""
        patcher = patch(f"{LOADER_MODULE}.smarter_cached_objects", MagicMock(smarter_account=self.account))
        patcher.start()
        self.addCleanup(patcher.stop)

    def owner_profile(self) -> UserProfile:
        """The non-admin user, made an administrator of this account, so that they may apply Secrets."""
        owner = UserProfile.objects.get(pk=self.non_admin_user_profile.pk)
        owner.is_account_admin = True
        owner.save()
        self.addCleanup(UserProfile.objects.filter(pk=owner.pk).update, is_account_admin=False)
        return owner

    def test_owned_folder_is_applied_as_its_owner(self):
        """Test that a manifest of an owned folder belongs to its owner, and owners.yaml isn't read as a manifest."""
        owner = self.owner_profile()
        self.as_smarter_account()
        self.use_repo(self.owned_repo(self.non_admin_user.username, str(self.account.account_number)))
        output = self.run_command()
        self.assertTrue(Secret.objects.filter(name=self.secret_name, user_profile=owner).exists())
        self.assertNotIn("owners.yaml", output)

    def test_owned_folder_is_skipped_outside_the_smarter_account(self):
        """Test that loading into another account, as initialize_account does, skips the owned folders."""
        self.owner_profile()
        self.use_repo(self.owned_repo(self.non_admin_user.username, str(self.account.account_number)))
        output = self.run_command()
        self.assertIn(f"Skipped departments/hr/secret.yaml: it belongs to {self.non_admin_user.username}", output)
        self.assertFalse(Secret.objects.filter(name=self.secret_name).exists())

    def test_missing_owner_fails_its_manifests(self):
        """Test that an owner who doesn't exist fails the manifests of their folder."""
        self.as_smarter_account()
        self.use_repo(self.owned_repo("no_such_owner_x", str(self.account.account_number)))
        with self.assertRaisesRegex(CommandError, "its owner no_such_owner_x doesn't exist"):
            self.run_command()
        self.assertFalse(Secret.objects.filter(name=self.secret_name).exists())

    def test_owned_manifests_come_after_the_users(self):
        """Test that an owned folder's Secret, which a User owns, is applied after the Users, unlike other Secrets."""
        root = self.repo(
            {
                "secrets/shared.yaml": manifest("Secret", "shared"),
                "org/users/owner.yaml": manifest("User", "owner"),
                "departments/hr/secret.yaml": manifest("Secret", "hr"),
                "departments/hr/connection.yaml": manifest("SqlConnection", "hr_db"),
            }
        )
        command = Command(stdout=StringIO())
        command.owners_config = RepositoryOwnersConfig.model_validate(
            {"owners": [{"path": "departments/hr", "username": "owner", "accountNumber": "1234-5678-0001"}]}
        )
        paths = [m.path for m in command.find_manifests(root)]
        self.assertEqual(
            paths,
            [
                "secrets/shared.yaml",
                "org/users/owner.yaml",
                "departments/hr/secret.yaml",
                "departments/hr/connection.yaml",
            ],
        )

    def test_the_organization_is_applied_by_the_loader(self):
        """Test that Account and User manifests are applied by load_from_github's own user, wherever they are."""
        command = Command(stdout=StringIO())
        command.owners_config = RepositoryOwnersConfig.model_validate(
            {"owners": [{"path": "org", "username": "someone", "accountNumber": "1234-5678-0001"}]}
        )
        for kind in ("Account", "User"):
            item = RepositoryManifest(path=f"org/{kind}.yaml", filespec="/x", kind=kind, name="x", manifest={})
            self.assertEqual(command.owner_profile_for(item, self.user_profile), self.user_profile)
        outside = RepositoryManifest(path="other/s.yaml", filespec="/x", kind="Secret", name="x", manifest={})
        self.assertEqual(command.owner_profile_for(outside, self.user_profile), self.user_profile)


class TestLoadFromGithubApply(TestAccountMixin):
    """Test apply(): one manifest, from its file, a template, or a given manifest, in a transaction."""

    def setUp(self):
        super().setUp()
        self.secret_name = f"test_lfg_apply_{self.hash_suffix}".lower()
        self.addCleanup(Secret.objects.filter(name=self.secret_name).delete)
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)
        self.command = Command(stdout=StringIO(), stderr=StringIO())

    def write(self, filename: str, content: str) -> str:
        filespec = os.path.join(self.folder, filename)
        with open(filespec, "w", encoding="utf-8") as f:
            f.write(content)
        return filespec

    def test_applies_a_file(self):
        filespec = self.write("s.yaml", manifest("Secret", self.secret_name, "  config:\n    value: x\n"))
        self.command.verbose = True
        self.assertIsNone(self.command.apply(filespec, self.user_profile))
        self.assertTrue(Secret.objects.filter(name=self.secret_name, user_profile=self.user_profile).exists())
        self.assertIn(f"Applied {filespec}.", self.command.stdout.getvalue())

    def test_fills_in_a_template(self):
        filespec = self.write(
            "s.yaml.tpl",
            manifest("Secret", self.secret_name, "  config:\n    value: ${environment_platform_domain}\n"),
        )
        with patch(f"{LOADER_MODULE}.call_command") as call:
            self.assertIsNone(self.command.apply(filespec, self.user_profile))
        self.assertIn(manifest_template_values()["environment_platform_domain"], call.call_args.kwargs["manifest"])
        self.assertNotIn("filespec", call.call_args.kwargs)

    def test_missing_reference_fails_or_is_skipped(self):
        """Test that a manifest that names a resource that doesn't exist fails, or with --skip_missing_references is skipped."""
        filespec = self.write("m.yaml", manifest("MCPClient", self.secret_name))
        missing = SAMBrokerNotFoundError(message="Secret nope not found.", thing="MCPClient")
        with patch(f"{LOADER_MODULE}.call_command", side_effect=missing):
            failure = self.command.apply(filespec, self.user_profile)
            assert failure is not None
            self.assertRegex(failure, "^m.yaml: SAMBrokerNotFoundError: ")
            self.assertEqual(self.command.skipped, set())
            self.command.skip_missing_references = True
            self.assertIsNone(self.command.apply(filespec, self.user_profile))
        self.assertEqual(self.command.skipped, {filespec})
        self.assertIn(
            "Skipped m.yaml: it names a resource that this platform doesn't have. Secret nope not found.",
            self.command.stdout.getvalue(),
        )

    def test_skipped_manifests_are_counted(self):
        """Test that the command reports a skipped manifest, neither as applied nor as failed."""
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        os.makedirs(os.path.join(root, "secrets"))
        with open(os.path.join(root, "secrets", "s.yaml"), "w", encoding="utf-8") as f:
            f.write(manifest("Secret", self.secret_name))

        def fake_apply(command, filespec, user_profile, manifest=None):
            command.skipped.add(filespec)

        out = StringIO()
        with (
            patch.object(Command, "clone_repo", side_effect=lambda p: shutil.copytree(root, p, dirs_exist_ok=True)),
            patch.object(Command, "apply", autospec=True, side_effect=fake_apply),
        ):
            call_command(
                "load_from_github", url=URL, username=self.admin_user.username, skip_missing_references=True, stdout=out
            )
        self.assertNotIn("Applied Secret", out.getvalue())
        self.assertIn("Applied the 0 manifests of", out.getvalue())
        self.assertIn("and skipped 1 that name a resource that doesn't exist.", out.getvalue())

    def test_failure_is_returned(self):
        filespec = self.write("bad.yaml", manifest("Secret", self.secret_name))
        with patch(f"{LOADER_MODULE}.call_command", side_effect=SystemExit(1)):
            self.assertEqual(self.command.apply(filespec, self.user_profile), "bad.yaml: SystemExit: 1")

    def test_a_client_error_is_not_logged_as_an_error(self):
        """A manifest that fails by its user's error is logged at WARNING; a platform failure at ERROR (#1196)."""
        filespec = self.write("bad.yaml", manifest("Secret", self.secret_name))
        refused = SAMBrokerPermissionError(message="Only superusers can apply Account manifests.", thing="Account")
        with patch(f"{LOADER_MODULE}.call_command", side_effect=refused):
            with self.assertLogs(LOADER_MODULE, level="DEBUG") as logs:
                self.assertIsNotNone(self.command.apply(filespec, self.user_profile))
        levels = [record.levelname for record in logs.records]
        self.assertIn("WARNING", levels)
        self.assertNotIn("ERROR", levels)

        with patch(f"{LOADER_MODULE}.call_command", side_effect=RuntimeError("boom")):
            with self.assertLogs(LOADER_MODULE, level="ERROR") as logs:
                self.assertIsNotNone(self.command.apply(filespec, self.user_profile))
        self.assertIn("RuntimeError: boom", logs.output[0])


class TestLoadFromGithubLLMClients(TestAccountMixin, TestLLMClientQueuedTasksMixin):
    """Test the LLMClient helpers: keep_deployed(), missing_extensions() and deploy_llmclient().

    TestLLMClientQueuedTasksMixin records the tasks that saving or deleting an LLMClient queues.
    """

    deploy_default_api: MagicMock
    undeploy_default_api: MagicMock

    def setUp(self):
        super().setUp()
        self.name = f"test_lfg_llmclient_{self.hash_suffix}".lower()
        self.deploy_default_api = self.llmclient_tasks["deploy_default_api"]
        self.undeploy_default_api = self.llmclient_tasks["undeploy_default_api"]
        patcher = patch(f"{LOADER_MODULE}.queue_deploy_default_api")
        self.redeploy_default_api = patcher.start()
        self.addCleanup(patcher.stop)
        # deleted while TestLLMClientQueuedTasksMixin records delete_default_api, so that no task reaches a worker.
        self.addCleanup(lambda: LLMClient.objects.filter(name__startswith="test_lfg_llmclient_").delete())
        self.command = Command(stdout=StringIO(), stderr=StringIO())

    def llmclient(self, **fields) -> LLMClient:
        return LLMClient.objects.create(name=self.name, user_profile=self.user_profile, **fields)

    def test_deploy_skipped_reason(self):
        """Test that --deploy leaves staff-only LLMClients, and those of an owned folder, undeployed."""
        manifest = {"kind": "LLMClient", "metadata": {"name": self.name}, "spec": {"config": {"prompt": {}}}}
        self.command.user_profile = self.user_profile
        self.assertIsNone(self.command.deploy_skipped_reason(manifest, self.user_profile))
        owned_reason = self.command.deploy_skipped_reason(manifest, self.non_admin_user_profile)
        self.assertIn(f"it belongs to {self.non_admin_user.username}", str(owned_reason))
        staff_only = {"kind": "LLMClient", "spec": {"config": {"prompt": {"staffOnly": True}}}}
        self.assertEqual(self.command.deploy_skipped_reason(staff_only, self.user_profile), "it is staff-only.")

    def test_keep_deployed_copies_the_manifest(self):
        """Test that keep_deployed sets deployed on a copy, from the LLMClient that exists."""
        original = {"kind": "LLMClient", "metadata": {"name": self.name}}
        self.assertFalse(Command.keep_deployed(original, self.user_profile)["spec"]["config"]["prompt"]["deployed"])
        self.assertNotIn("spec", original)
        self.llmclient(deployed=True)
        self.assertTrue(Command.keep_deployed(original, self.user_profile)["spec"]["config"]["prompt"]["deployed"])

    def test_missing_extensions(self):
        missing = f"no-such-extension-{self.hash_suffix}"
        self.assertEqual(Command.missing_extensions([missing]), [missing])
        self.assertEqual(Command.missing_extensions([]), [])

    def test_deploys_an_llmclient_that_is_not_deployed(self):
        llmclient = self.llmclient()
        self.assertTrue(self.command.deploy_llmclient(self.name, self.user_profile))
        llmclient.refresh_from_db()
        self.assertTrue(llmclient.deployed)
        self.deploy_default_api.delay.assert_called_once()
        self.assertIn(f"Deploying LLMClient {self.name}", self.command.stdout.getvalue())

    def test_deployed_llmclient_is_left_as_it_is(self):
        """Test that a deployed LLMClient whose domain is verified queues neither an undeploy nor a deploy."""
        self.llmclient(deployed=True, dns_verification_status=LLMClient.DnsVerificationStatusChoices.VERIFIED)
        self.deploy_default_api.reset_mock()
        self.assertTrue(self.command.deploy_llmclient(self.name, self.user_profile))
        self.deploy_default_api.delay.assert_not_called()
        self.undeploy_default_api.delay.assert_not_called()
        self.redeploy_default_api.assert_not_called()
        self.assertIn(f"LLMClient {self.name} is deployed.", self.command.stdout.getvalue())

    def test_deployed_llmclient_with_unverified_domain_is_redeployed(self):
        """Test that a deployed LLMClient whose domain is not verified, or failed to verify, is deployed again."""
        llmclient = self.llmclient(deployed=True)
        for status in (*Command.UNVERIFIED_DNS_STATUSES, LLMClient.DnsVerificationStatusChoices.VERIFYING):
            with self.subTest(status=status):
                self.redeploy_default_api.reset_mock()
                LLMClient.objects.filter(id=llmclient.id).update(dns_verification_status=status)
                self.assertTrue(self.command.deploy_llmclient(self.name, self.user_profile))
                if status == LLMClient.DnsVerificationStatusChoices.VERIFYING:
                    # a domain that is being verified is left to the task that is verifying it.
                    self.redeploy_default_api.assert_not_called()
                else:
                    self.redeploy_default_api.assert_called_once()
                    queued_llmclient = self.redeploy_default_api.call_args.args[0]
                    self.assertEqual(queued_llmclient.pk, llmclient.pk)

    def test_missing_llmclient_fails(self):
        self.assertFalse(self.command.deploy_llmclient(f"{self.name}_none", self.user_profile))
        self.assertIn("does not exist", self.command.stderr.getvalue())

    def test_deploy_failure_fails(self):
        self.llmclient()
        with patch.object(LLMClient, "save", side_effect=RuntimeError("boom")):
            self.assertFalse(self.command.deploy_llmclient(self.name, self.user_profile))
        self.assertIn("Failed to deploy LLMClient", self.command.stderr.getvalue())
