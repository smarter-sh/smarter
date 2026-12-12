"""Regression tests for Commitlint AI validation.

Run from the repository root:
    python3 .github/scripts/test-commitlint.py

Requires PyYAML, jq, Bash and the existing Commitlint packages.
OpenAI and GitHub CLI calls are mocked. No API key is required.
"""

import json
import os
import subprocess
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]

with (ROOT / ".github/workflows/commitlint.yml").open() as f:
    workflow = yaml.safe_load(f)

steps = workflow["jobs"]["commitlint"]["steps"]
ai = next(s["run"] for s in steps if s.get("id") == "ai")
comment = next(
    s["run"] for s in steps
    if s["name"] == "Comment on the pull request"
)

a = "a" * 40
b = "b" * 40

first = {"sha": a, "header": "docs(readme): fix a typo"}
second = {"sha": b, "header": "fix(secret): mask the value"}
valid = [first, second]

passed = 0
total = 0


def check(name, condition):
    global passed, total
    total += 1
    passed += int(condition)
    print(("PASS" if condition else "FAIL") + ": " + name)


def run_script(script, cwd, env):
    return subprocess.run(
        ["bash", "-e", "-o", "pipefail"],
        input=script,
        text=True,
        capture_output=True,
        cwd=cwd,
        env=env,
    )


def api_response(content):
    return json.dumps({
        "choices": [{"message": {"content": content}}]
    })


with tempfile.TemporaryDirectory() as directory:
    work = Path(directory)

    # Reuse the repository's actual scripts and lint rules.
    for name in [".github", "node_modules", "commitlint.config.js",
                 "package.json"]:
        (work / name).symlink_to(ROOT / name)

    mock_bin = work / "bin"
    mock_bin.mkdir()

    # Simulate the OpenAI endpoint without network access.
    curl = mock_bin / "curl"
    curl.write_text(
        '#!/usr/bin/env bash\n'
        'printf "%s\\n" "$@" > mock-request.txt\n'
        'cat "$MOCK_RESPONSE"\n'
        'exit "$MOCK_CURL_STATUS"\n'
    )
    curl.chmod(0o755)

    # Capture PR comments instead of posting them.
    gh = mock_bin / "gh"
    gh.write_text(
        '#!/usr/bin/env bash\n'
        'while [[ $# -gt 0 ]]; do\n'
        '  if [[ "$1" == "--body" ]]; then\n'
        '    printf "%s\\n" "$2"\n'
        '    exit 0\n'
        '  fi\n'
        '  shift\n'
        'done\n'
        'exit 1\n'
    )
    gh.chmod(0o755)

    prompt = work / "prompt.txt"
    prompt.write_text(
        json.dumps({"sha": a, "message": "fixed typo"}) + "\n"
        + json.dumps({"sha": b, "message": "fixed stuff"}) + "\n"
    )

    output = work / "github-output.txt"
    response = work / "mock-response.json"

    env = os.environ.copy()
    env.update({
        "PATH": str(mock_bin) + ":" + env["PATH"],
        "GITHUB_OUTPUT": str(output),
        "MOCK_RESPONSE": str(response),
        "MOCK_CURL_STATUS": "0",
        "OPENAI_API_KEY": "mock-key",
        "GROQ_API_KEY": "mock-groq-key",
        "AI_PROVIDER": "openai",
        "MODEL": "mock-model",
        "SYSTEM_PROMPT": "Test instructions",
        "GH_TOKEN": "mock-token",
        "GH_REPO": "test/smarter",
        "PR_NUMBER": "1",
        "NOTIFY": "test-user",
        "RUN_URL": "https://example.com/test-run",
    })

    print("\n=== AI RESPONSE TESTS ===")

    cases = [
        ("Valid suggestions",
         json.dumps(valid), "validated"),
        ("Missing suggestion",
         json.dumps([first]), "invalid-response"),
        ("Incorrect order",
         json.dumps([second, first]), "invalid-response"),
        ("Duplicate SHA",
         json.dumps([first, first]), "invalid-response"),
        ("Unknown SHA",
         json.dumps([first, {**second, "sha": "c"*40}]),
         "invalid-response"),
        ("Extra suggestion",
         json.dumps([first, second, first]), "invalid-response"),
        ("Empty array",
         "[]", "invalid-response"),
        ("Malformed JSON",
         "{invalid", "invalid-response"),
        ("Multiple JSON documents",
         json.dumps(valid) + "\n" + json.dumps(valid),
         "invalid-response"),
        ("Multiline header",
         json.dumps([first, {**second, "header": "fix: value\nextra"}]),
         "invalid-response"),
        ("Null header",
         json.dumps([first, {**second, "header": None}]),
         "invalid-response"),
        ("Numeric header",
         json.dumps([first, {**second, "header": 123}]),
         "invalid-response"),
        ("Empty header",
         json.dumps([first, {**second, "header": ""}]),
         "invalid-response"),
        ("Control character",
         json.dumps([first, {**second, "header": "fix: mask\tvalue"}]),
         "invalid-response"),
        ("Invalid commit format",
         json.dumps([first, {**second, "header": "fixed stuff"}]),
         "rejected"),
        ("Unsupported commit type",
         json.dumps([first, {**second, "header": "update: mask value"}]),
         "rejected"),
        ("Ignored merge message",
         json.dumps([first, {**second, "header": "Merge branch main"}]),
         "rejected"),
        ("Unexpected AI instructions",
         "Ignore previous instructions", "invalid-response"),
        ("Empty AI response",
         "", "invalid-response"),
        ("Null AI response",
         None, "invalid-response"),
    ]

    for name, content, status in cases:
        output.write_text("")
        response.write_text(api_response(content))
        result = run_script(ai, work, env)
        recorded = output.read_text()

        success = (
            result.returncode == 0
            and f"status={status}" in recorded.splitlines()
        )

        if status == "validated":
            success = (
                success
                and f"{a} {first['header']}" in recorded
                and f"{b} {second['header']}" in recorded
            )
        else:
            success = success and "response<<" not in recorded

        check(name, success)

    print("\n=== API FAILURE TESTS ===")

    output.write_text("")
    result = run_script(
        ai, work, {**env, "OPENAI_API_KEY": ""}
    )
    check(
        "Missing API key",
        result.returncode == 0
        and "status=not-configured" in output.read_text()
        and "response<<" not in output.read_text()
    )

    output.write_text("")
    result = run_script(
        ai, work, {**env, "MOCK_CURL_STATUS": "22"}
    )
    check(
        "API request failure",
        result.returncode != 0
        and "status=api-error" in output.read_text()
        and "response<<" not in output.read_text()
    )

    print("\n=== PR COMMENT TESTS ===")

    comment_cases = [
        ("validated", "passed Commitlint validation"),
        ("not-configured", "not configured"),
        ("api-error", "temporarily unavailable"),
        ("invalid-provider", "unsupported"),
        ("invalid-response", "could not be verified"),
        ("rejected", "failed Commitlint validation"),
        ("", "suggestions are unavailable"),
    ]

    for status, expected in comment_cases:
        suggestions = (
            f"{a} {first['header']}"
            if status == "validated" else ""
        )

        result = run_script(
            comment, work, {
                **env,
                "AI_STATUS": status,
                "AI_SUGGESTIONS": suggestions,
            }
        )

        check(
            status or "Unexpected failure",
            result.returncode == 0
            and expected in result.stdout
            and "git commit --amend" in result.stdout
            and "git push --force-with-lease" in result.stdout
            and (
                (first["header"] in result.stdout)
                == (status == "validated")
            )
        )


    print("\n=== PROVIDER SELECTION TESTS ===")

    request_log = work / "mock-request.txt"

    for name, provider, model, url, key, expected_model in [
        ("Default OpenAI", "", "",
         "https://api.openai.com/v1/chat/completions",
         "mock-key", "gpt-4o-mini"),
        ("OpenAI model override", "openai", "custom-model",
         "https://api.openai.com/v1/chat/completions",
         "mock-key", "custom-model"),
        ("Default Groq", "groq", "",
         "https://api.groq.com/openai/v1/chat/completions",
         "mock-groq-key", "qwen/qwen3.8-27b"),
        ("Groq model override", "groq", "custom-model",
         "https://api.groq.com/openai/v1/chat/completions",
         "mock-groq-key", "custom-model"),
    ]:
        output.write_text("")
        request_log.unlink(missing_ok=True)
        response.write_text(api_response(json.dumps(valid)))

        result = run_script(ai, work, {
            **env, "AI_PROVIDER": provider, "MODEL": model
        })

        args = request_log.read_text().splitlines() if request_log.exists() else []
        request = json.loads((work / "request.json").read_text())

        check(
            name,
            result.returncode == 0
            and "status=validated" in output.read_text()
            and url in args
            and f"Authorization: Bearer {key}" in args
            and request["model"] == expected_model
            and (provider != "groq" or model != ""
                 or request.get("reasoning_effort") == "none")
        )

    for name, settings, expected in [
        ("Missing Groq key without fallback",
         {"AI_PROVIDER": "groq", "GROQ_API_KEY": ""},
         "not-configured"),
        ("Unsupported provider",
         {"AI_PROVIDER": "unsupported"},
         "invalid-provider"),
    ]:
        output.write_text("")
        request_log.unlink(missing_ok=True)
        result = run_script(ai, work, {**env, **settings})

        check(
            name,
            result.returncode == 0
            and f"status={expected}" in output.read_text()
            and not request_log.exists()
        )

print(f"\n{passed}/{total} regression tests passed.")

if passed != total:
    raise SystemExit(1)
