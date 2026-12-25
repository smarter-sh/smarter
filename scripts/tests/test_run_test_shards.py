"""Tests of scripts/run_test_shards.py: its names, its commands, and how it reads a shard's output."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import run_test_shards  # noqa: E402  pylint: disable=wrong-import-position

PASSING_LOG = """\
[2026-11-08 00:01:16 +0000] - INFO - MainProcess - smarter.settings.base ...
......s.....
----------------------------------------------------------------------
Ran 812 tests in 1204.551s

OK (skipped=26)
"""

FAILING_LOG = """\
\x1b[1;31m[2026-11-08] ERROR something logged\x1b[0m
======================================================================
FAIL: test_detail (smarter.apps.backoffice.prompt.tests.test_views.TestWorkbench.test_detail)
----------------------------------------------------------------------
Traceback (most recent call last):
AssertionError: 404 != 200
======================================================================
ERROR: test_list (smarter.apps.core.secret.tests.test_views.TestSecretViews.test_list)
----------------------------------------------------------------------
Traceback (most recent call last):
RuntimeError: boom
----------------------------------------------------------------------
Ran 790 tests in 1100.2s

FAILED (failures=1, errors=1, skipped=3)
"""


class TestNames(unittest.TestCase):
    """Each shard has a Compose project of its own, and Compose names its containers after it."""

    def test_project_and_container(self):
        self.assertEqual(run_test_shards.project(3), "smarter-shard-3")
        self.assertEqual(run_test_shards.container(3, "smarter-api"), "smarter-shard-3-smarter-api-1")

    def test_compose_names_the_project_and_the_shard_file(self):
        command = run_test_shards.compose(2, "up", "-d")
        self.assertEqual(command[:4], ["docker", "compose", "-p", "smarter-shard-2"])
        self.assertEqual(command[4:6], ["-f", str(run_test_shards.COMPOSE_FILE)])
        self.assertEqual(command[6:], ["up", "-d"])
        self.assertTrue(run_test_shards.COMPOSE_FILE.is_file())

    def test_test_command_runs_one_shard_in_its_api(self):
        command = run_test_shards.test_command(3, 8, ["smarter.apps.core.account", "smarter.apps.core.secret"])
        self.assertEqual(command[:4], ["docker", "exec", "-e", "SMARTER_TEST_SHARD=3/8"])
        self.assertEqual(command[4], "smarter-shard-3-smarter-api-1")
        self.assertIn("python manage.py test smarter.apps.core.account smarter.apps.core.secret --noinput", command[-1])

    def test_test_command_passes_the_vendor_switch(self):
        """SMARTER_TEST_VENDOR, set where the shards are started, reaches each shard's api, and only then."""
        with patch.dict(os.environ, {"SMARTER_TEST_VENDOR": "true"}):
            command = run_test_shards.test_command(1, 2, ["smarter"])
        self.assertEqual(command[4:6], ["-e", "SMARTER_TEST_VENDOR=true"])
        with patch.dict(os.environ, clear=False) as environment:
            environment.pop("SMARTER_TEST_VENDOR", None)
            command = run_test_shards.test_command(1, 2, ["smarter"])
        self.assertNotIn("SMARTER_TEST_VENDOR=true", command)


class TestParseLog(unittest.TestCase):
    """A shard's result comes from the runner's last lines, and its failures from FAIL: and ERROR: lines."""

    def test_passing(self):
        result = run_test_shards.parse_log(1, PASSING_LOG)
        self.assertEqual(result.ran, 812)
        self.assertTrue(result.ok)
        self.assertEqual(result.summary, "OK (skipped=26)")
        self.assertEqual(result.failures, [])

    def test_failing_with_colors(self):
        result = run_test_shards.parse_log(2, FAILING_LOG)
        self.assertEqual(result.ran, 790)
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "FAILED (failures=1, errors=1, skipped=3)")
        self.assertEqual(
            result.failures,
            [
                "FAIL: test_detail (smarter.apps.backoffice.prompt.tests.test_views.TestWorkbench.test_detail)",
                "ERROR: test_list (smarter.apps.core.secret.tests.test_views.TestSecretViews.test_list)",
            ],
        )

    def test_a_shard_that_never_finished_has_failed(self):
        """E.g.

        a container killed for running out of memory: no Ran line, so no result.
        """
        result = run_test_shards.parse_log(3, "......\nKilled\n")
        self.assertIsNone(result.ran)
        self.assertFalse(result.ok)
        self.assertEqual(result.summary, "no result")


class TestReport(unittest.TestCase):
    """The report lists each shard, the total, and every failing test."""

    def test_report(self):
        results = [run_test_shards.parse_log(1, PASSING_LOG), run_test_shards.parse_log(2, FAILING_LOG)]
        output = io.StringIO()
        with redirect_stdout(output):
            passed = run_test_shards.report(results, Path("test-shards"))
        self.assertFalse(passed)
        text = output.getvalue()
        self.assertIn("shard 1: ran 812 tests, OK (skipped=26)", text)
        self.assertIn("1602 tests in 2 shards: FAILED", text)
        self.assertIn("FAIL: test_detail", text)


class TestIdealShards(unittest.TestCase):
    """The number of shards is the fewer of what Docker's memory allows and what its CPUs allow."""

    GIB = run_test_shards.GIB

    def test_memory_is_the_limit(self):
        """Docker Desktop with 16 CPUs and 47.2 GiB: (47.2 - 3) / 4.75 = 9 by memory, (16 - 1) / 1 = 15 by CPU."""
        resources = run_test_shards.DockerResources(cpus=16, memory_bytes=50651189248)
        self.assertEqual(run_test_shards.ideal_shards(resources), 9)

    def test_cpus_are_the_limit(self):
        resources = run_test_shards.DockerResources(cpus=4, memory_bytes=64 * self.GIB)
        self.assertEqual(run_test_shards.ideal_shards(resources), 3)

    def test_at_least_one_shard(self):
        resources = run_test_shards.DockerResources(cpus=1, memory_bytes=2 * self.GIB)
        self.assertEqual(run_test_shards.ideal_shards(resources), 1)


class TestDockerResources(unittest.TestCase):
    """Docker's CPUs and memory come from docker info."""

    def test_reads_ncpu_and_memtotal(self):
        info = {"NCPU": 16, "MemTotal": 50651189248, "OperatingSystem": "Docker Desktop"}
        completed = run_test_shards.subprocess.CompletedProcess(args=[], returncode=0, stdout=json.dumps(info))
        with patch.object(run_test_shards, "run", return_value=completed) as run:
            resources = run_test_shards.docker_resources()
        self.assertEqual(resources, run_test_shards.DockerResources(cpus=16, memory_bytes=50651189248))
        self.assertEqual(run.call_args.args[0][:2], ["docker", "info"])

    def test_choose_shards_prefers_the_option(self):
        with patch.object(run_test_shards, "docker_resources") as resources:
            self.assertEqual(run_test_shards.choose_shards(3, ["smarter"]), 3)
        resources.assert_not_called()

    def test_part_of_the_suite_runs_in_one_shard(self):
        with patch.object(run_test_shards, "docker_resources") as resources:
            shards = run_test_shards.choose_shards(None, ["smarter.apps.core.account.tests.test_activation"])
        self.assertEqual(shards, 1)
        resources.assert_not_called()

    def test_choose_shards_asks_docker_without_the_option(self):
        resources = run_test_shards.DockerResources(cpus=16, memory_bytes=50651189248)
        output = io.StringIO()
        with patch.object(run_test_shards, "docker_resources", return_value=resources), redirect_stdout(output):
            shards = run_test_shards.choose_shards(None, ["smarter"])
        self.assertEqual(shards, 9)
        self.assertIn("Docker has 16 CPUs and 47.2 GiB of memory: room for 9 shards.", output.getvalue())


class TestDump(unittest.TestCase):
    """The copy of the local database loads into a server that has none of the local one's procedures."""

    def test_leaves_out_the_grants_on_procedures(self):
        user = b"CREATE USER `smarter_app_storage`@`%`;\n"
        grant = b"GRANT EXECUTE ON PROCEDURE `smarter_app_storage`.`drop_app_database` TO `smarter_app_storage`@`%`;\n"
        # a row may hold bytes that are not text.
        row = b"INSERT INTO `journal` VALUES ('GRANT EXECUTE ON PROCEDURE \xc6');\n"
        with tempfile.TemporaryDirectory() as folder:
            dump = Path(folder) / "dump.sql"
            dump.write_bytes(user + grant + row)
            run_test_shards.without_procedure_grants(dump)
            self.assertEqual(dump.read_bytes(), user + row)


class TestMain(unittest.TestCase):
    """Main() stops every stack it started, and fails when a step fails."""

    def test_fails_when_docker_does_not_answer(self):
        with (
            patch.object(run_test_shards, "docker_resources", side_effect=RuntimeError("docker info failed")),
            patch.object(run_test_shards, "dump_database") as dump,
            patch("sys.stderr", new_callable=io.StringIO) as stderr,
        ):
            status = run_test_shards.main([])
        self.assertEqual(status, 1)
        self.assertIn("docker info failed", stderr.getvalue())
        dump.assert_not_called()

    def test_runs_the_shards_docker_has_room_for(self):
        result = run_test_shards.parse_log(1, PASSING_LOG)
        resources = run_test_shards.DockerResources(cpus=4, memory_bytes=64 * run_test_shards.GIB)
        with tempfile.TemporaryDirectory() as out:
            with (
                patch.object(run_test_shards, "docker_resources", return_value=resources),
                patch.object(run_test_shards, "dump_database", return_value=Path(out) / "dump.sql"),
                patch.object(run_test_shards, "start_shard") as start,
                patch.object(run_test_shards, "run_shard", return_value=result) as run_shard,
                patch.object(run_test_shards, "stop_shard"),
                redirect_stdout(io.StringIO()),
            ):
                status = run_test_shards.main(["--out", out])
        self.assertEqual(status, 0)
        self.assertEqual(start.call_count, 3)
        self.assertEqual({call.args[1] for call in run_shard.call_args_list}, {3})

    def test_stops_the_stacks_after_a_failed_start(self):
        with tempfile.TemporaryDirectory() as out:
            with (
                patch.object(run_test_shards, "dump_database", return_value=Path(out) / "dump.sql"),
                patch.object(run_test_shards, "start_shard", side_effect=RuntimeError("no memory")),
                patch.object(run_test_shards, "stop_shard") as stop,
                redirect_stdout(io.StringIO()),
                patch("sys.stderr", new_callable=io.StringIO),
            ):
                status = run_test_shards.main(["--shards", "2", "--out", out])
        self.assertEqual(status, 1)
        self.assertEqual(sorted(call.args[0] for call in stop.call_args_list), [1, 2])

    def test_keep_leaves_the_stacks_running(self):
        result = run_test_shards.parse_log(1, PASSING_LOG)
        with tempfile.TemporaryDirectory() as out:
            with (
                patch.object(run_test_shards, "dump_database", return_value=Path(out) / "dump.sql"),
                patch.object(run_test_shards, "start_shard"),
                patch.object(run_test_shards, "run_shard", return_value=result),
                patch.object(run_test_shards, "stop_shard") as stop,
                redirect_stdout(io.StringIO()),
            ):
                status = run_test_shards.main(["--shards", "1", "--out", out, "--keep"])
        self.assertEqual(status, 0)
        stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
