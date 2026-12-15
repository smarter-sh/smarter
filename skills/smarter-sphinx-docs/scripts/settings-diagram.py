#!/usr/bin/env python3
"""
Draw docs/source/_static/settings-data-flow.svg, the settings diagram of.

docs/source/smarter-platform/configuration.rst: how Smarter initializes its settings, from the
deployment's and the developer's sources to the values that Django runs with.

Usage: settings-diagram.py [output.svg]   (default: the file above, from the repository root)

The boxes are the calls to box() in the four column sections, and the arrows the calls to
arrow() after them. Edit those, run the script, and render the result to check it:
rsvg-convert -w 1875 <svg> -o <scratchpad>/settings.png.
"""

import os
import sys
from xml.sax.saxutils import escape

FONT = "Lato, 'Helvetica Neue', Arial, sans-serif"
W, H = 1250, 1236
GREEN, GREEN_LIGHT = "#1A7F37", "#E7F6EC"
BLUE, BLUE_LIGHT, GREY, INK, MUTED, LINE = "#2980B9", "#DCEBF7", "#8C959F", "#24292F", "#57606A", "#D0D7DE"
out = []


def text(x, y, s, size=11.5, weight="normal", fill=INK, anchor="start", italic=False):
    style = ' font-style="italic"' if italic else ""
    out.append(
        f'<text x="{x}" y="{y}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}"{style}>{escape(s)}</text>'
    )


BOXES = {}


def box(key, x, y, w, title, lines, kind="plain", code=None):
    """A box with a title bar; ``code`` is a monospaced subtitle; returns its height."""
    h = 34 + (18 if code else 0) + 17 * len(lines) + 10
    fill, head, title_fill, body = {
        "plain": ("#FFFFFF", "#EAEEF2", INK, INK),
        "source": ("#FFFFFF", "#FFF1E5", "#8A4600", INK),
        "core": (BLUE, BLUE, "#FFFFFF", "#FFFFFF"),
        "django": ("#FFFFFF", "#E7F6EC", "#116329", INK),
    }[kind]
    out.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" stroke="{LINE if kind != "core" else BLUE}"/>'
    )
    out.append(f'<path d="M{x},{y + 9} a9,9 0 0 1 9,-9 h{w - 18} a9,9 0 0 1 9,9 v17 h-{w} z" fill="{head}"/>')
    text(x + 12, y + 18, title, size=13, weight="bold", fill=title_fill)
    cy = y + 42
    if code:
        out.append(
            f'<text x="{x + 12}" y="{cy}" font-family="SFMono-Regular, Menlo, Consolas, monospace" font-size="10.5" '
            f'fill="{BLUE_LIGHT if kind == "core" else MUTED}">{escape(code)}</text>'
        )
        cy += 18
    for line in lines:
        text(x + 12, cy, line, fill=body)
        cy += 17
    BOXES[key] = (x, y, w, h)
    return h


def arrow(points, dashed=False, label=None, label_at=None):
    d = "M" + " L".join(f"{px},{py}" for px, py in points)
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    out.append(f'<path d="{d}" fill="none" stroke="{GREY}" stroke-width="1.6"{dash} marker-end="url(#head)"/>')
    if label:
        lx, ly = label_at
        text(lx, ly, label, size=10.5, fill=MUTED, anchor="middle", italic=True)


def right(k, dy=0):
    x, y, w, h = BOXES[k]
    return (x + w, y + h / 2 + dy)


def left(k, dy=0):
    x, y, w, h = BOXES[k]
    return (x - 2, y + h / 2 + dy)


def top(k, dx=0):
    x, y, w, h = BOXES[k]
    return (x + w / 2 + dx, y - 2)


def bottom(k, dx=0):
    x, y, w, h = BOXES[k]
    return (x + w / 2 + dx, y + h)


out.append(
    f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
    'aria-labelledby="t d">'
)
out.append('<title id="t">How Smarter initializes its settings</title>')
out.append(
    '<desc id="d">Sources: on Kubernetes, the GitHub Actions secrets, the Kubernetes Secrets that '
    "smarter-infrastructure creates (mysql-smarter, mysql-root, smarter-admin, smarter-django-secret-key, "
    "aws-ses-config, smarter-redis-password and smarter-redis-users) and the Helm chart, whose values hold the "
    "settings and whose files/credentials.json says which kinds of pod hold each credential; locally, .env and "
    "overrides/settings.yaml. The deploy action reads five of the Kubernetes Secrets, puts the settings in the "
    "release's env and the providers' and services' api keys in bootstrapSecrets, and runs helm upgrade. The Helm "
    "release gives each kind of pod a Secret of its own, read with envFrom: the api, the worker, the "
    "infrastructure worker and the init Job get every setting but the credentials that other kinds hold; Celery "
    "beat, the migrate Job, the backup Job and the bastion get only the few keys on their allowlists; the tool "
    "worker and the Extension worker get a short list of settings and their own Redis user's password, and no "
    "other credential. The api keys go to the Kubernetes Secret smarter-bootstrap-secrets, which only the init "
    "Job mounts, as files, and the Docker Hub credentials only to the image-pull Secret. Locally, Docker Compose "
    "reads .env into every container but the tool workers, and mounts overrides/ and, in smarter-api, "
    "bootstrap-secrets/. smarter_settings reads each of its fields from its variable, else uses the default "
    "declared on the field, and validates them; every credential is a SecretStr. SERVICE_TYPE identifies the kind "
    "of pod, and thus the set of settings it will be provided. Django's settings modules, base.py, base_aws.py and the environment's module, "
    "derive from smarter_settings; the overrides file and DJANGO_* variables overwrite them. At startup, "
    "initialize_bootstrap_secrets turns the files into Fernet-encrypted Smarter Secrets, and the logs, the "
    "initialize commands and the web console read the result. A table shows, for each of the ten kinds of pod, "
    "which settings and which credentials it receives.</desc>"
)
out.append(
    f'<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
    f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{GREY}"/></marker></defs>'
)
out.append(f'<rect width="{W}" height="{H}" rx="14" fill="#F6F8FA"/>')
text(W / 2, 34, "How Smarter initializes its settings", size=20, weight="bold", anchor="middle")
text(
    W / 2,
    54,
    "from the sources a deployment or a developer controls, to the values that Django runs with",
    size=12,
    fill=MUTED,
    anchor="middle",
)

COLS = [(28, 250), (336, 250), (644, 280), (984, 238)]
for (x, w), heading in zip(COLS, ["1 · Sources", "2 · Delivery", "3 · smarter_settings", "4 · Django settings"]):
    text(x, 86, heading, size=14, weight="bold", fill=BLUE)
    out.append(f'<rect x="{x}" y="92" width="{w}" height="2" fill="{BLUE}" fill-opacity="0.35"/>')

# --- 1 · Sources ------------------------------------------------------------------------------------
x, w = COLS[0]
text(x, 114, "Kubernetes: alpha, prod, …", size=11, weight="bold", fill=MUTED)
box(
    "gha",
    x,
    122,
    w,
    "GitHub Actions",
    ["settings, and the providers' api keys", "each environment's settings file"],
    "source",
    code="smarter-deploy: deploy.yml",
)
box(
    "k8s",
    x,
    222,
    w,
    "Kubernetes Secrets",
    [
        "mysql-smarter · mysql-root · smarter-admin",
        "smarter-django-secret-key · aws-ses-config",
        "smarter-redis-password · smarter-redis-users",
    ],
    "source",
    code="Terraform: smarter-infrastructure",
)
box(
    "helm",
    x,
    340,
    w,
    "Helm chart",
    ["values.yaml env: SMARTER_*, DJANGO_*", "credentials.json: the kinds of pod", "that hold each credential"],
    "source",
    code="helm/charts/smarter",
)
out.append(f'<rect x="{x}" y="470" width="{w}" height="1" fill="{LINE}"/>')
text(x, 490, "Local: make run, Docker Compose", size=11, weight="bold", fill=MUTED)
box(
    "dotenv",
    x,
    498,
    w,
    ".env",
    ["your own copy of .env.example;", "make adds a new Fernet key", "never committed"],
    "source",
    code="./.env",
)
box(
    "overrides",
    x,
    616,
    w,
    "Overrides file",
    ["Django overrides, in YAML", "local development only"],
    "source",
    code="overrides/settings.yaml",
)

# --- 2 · Delivery -----------------------------------------------------------------------------------
x, w = COLS[1]
box(
    "deploy",
    x,
    150,
    w,
    "Deploy action",
    [
        "reads five Kubernetes Secrets;",
        "settings go to the values' env,",
        "api keys to bootstrapSecrets",
        "runs helm upgrade",
    ],
    code=".github/actions/deploy",
)
box(
    "release",
    x,
    320,
    w,
    "Helm release",
    [
        "a Secret per kind of pod, without the",
        "credentials that other kinds hold;",
        "beat, the Jobs, bastion: an allowlist;",
        "tool workers: few settings, own Redis",
        "user. Api keys: bootstrap-secrets, files",
        "in the init Job only (see the table)",
    ],
    code="_helpers.tpl: smarter.podEnv",
)
box(
    "compose",
    x,
    530,
    w,
    "Docker Compose",
    ["env_file: .env, not in the tool workers", "overrides/; bootstrap-secrets/ in api"],
    code="docker-compose.yml",
)

# --- 3 · smarter_settings ----------------------------------------------------------------------------
x, w = COLS[2]
box(
    "environ",
    x,
    112,
    w,
    "Environment variables",
    [
        "SMARTER_PLATFORM_* · SMARTER_APP_*",
        "SMARTER_SUBSYSTEM_* · DJANGO_*",
        "DJANGO_SETTINGS_MODULE · SERVICE_TYPE",
        "AWS_* · GITHUB_TOKEN",
    ],
    code="os.environ",
)
box(
    "envsource",
    x,
    330,
    w,
    "Pydantic env source",
    ["field name: SMARTER_NAME;", "else the field's default"],
    code="smarter.common.conf.settings",
)
box(
    "settings",
    x,
    440,
    w,
    "smarter_settings",
    [
        "validated by Pydantic;",
        "every credential is a SecretStr;",
        "SERVICE_TYPE identifies the kind of pod,",
        "and thus the set of settings",
        "it will be provided",
    ],
    "core",
    code="smarter.common.conf",
)

# --- 4 · Django settings -----------------------------------------------------------------------------
x, w = COLS[3]
box(
    "django",
    x,
    112,
    w,
    "Settings modules",
    [
        "① base/",
        "② base_aws.py, on AWS only",
        "③ local · alpha · beta · next · prod",
        "derived from smarter_settings",
    ],
    "django",
    code="DJANGO_SETTINGS_MODULE",
)
box(
    "apply",
    x,
    272,
    w,
    "apply_overrides",
    ["④ overrides/settings.yaml", "⑤ DJANGO_* variables", "each supersedes all before it"],
    "django",
    code="smarter.settings.utils.overrides",
)
box(
    "runtime",
    x,
    408,
    w,
    "At startup, and after",
    [
        "READY: the kind of pod, its checks",
        "the settings diagnostics, and",
        "every SMARTER_PLATFORM_* value",
        "each app: its SMARTER_APP_* values",
        "initialize_bootstrap_secrets: the files",
        "become encrypted Smarter Secrets",
        "web console: session api, branding",
    ],
    code="logs · manage.py · web console",
)

# --- arrows ------------------------------------------------------------------------------------------
gx, gy = right("gha")
dx, dy = left("deploy", -22)
arrow([(gx, gy), (gx + 22, gy), (gx + 22, dy), (dx, dy)])
kx, ky = right("k8s")
dx2, dy2 = left("deploy", 22)
arrow([(kx, ky), (kx + 22, ky), (kx + 22, dy2), (dx2, dy2)])
hx, hy = right("helm")
rx, ry = left("release")
arrow([(hx, hy), (hx + 22, hy), (hx + 22, ry), (rx, ry)])
arrow(
    [bottom("deploy"), top("release")],
    label="values JSON",
    label_at=(BOXES["deploy"][0] + 186, (BOXES["deploy"][1] + BOXES["deploy"][3] + BOXES["release"][1]) / 2 + 4),
)
ex, ey = right("dotenv")
cx, cy = left("compose", -10)
arrow([(ex, ey), (ex + 22, ey), (ex + 22, cy), (cx, cy)])
ux, uy = right("overrides")
cx2, cy2 = left("compose", 14)
arrow([(ux, uy), (ux + 22, uy), (ux + 22, cy2), (cx2, cy2)], dashed=True)

ex3, ey3 = left("environ")
arrow([right("release", -18), (ex3 - 30, right("release", -18)[1]), (ex3 - 30, ey3 + 14), (ex3, ey3 + 14)])
text(right("release")[0] + 4, right("release", -18)[1] - 6, "envFrom", size=10.5, fill=MUTED, italic=True)
arrow([right("compose"), (ex3 - 14, right("compose")[1]), (ex3 - 14, ey3 + 32), (ex3, ey3 + 32)])
text(right("compose")[0] + 4, right("compose")[1] - 6, "env_file", size=10.5, fill=MUTED, italic=True)

envb = (BOXES["environ"][0] + 56, BOXES["environ"][1] + BOXES["environ"][3])
arrow([envb, (envb[0], BOXES["envsource"][1] - 2)])
arrow([bottom("envsource"), top("settings")])

# DJANGO_SETTINGS_MODULE picks the module
arrow([right("environ", -20), left("django", -20)])
# DJANGO_* variables supersede
jx = right("environ")[0] + 20
arrow(
    [right("environ", 26), (jx, right("environ", 26)[1]), (jx, left("apply", -12)[1]), left("apply", -12)], dashed=True
)
text(jx - 4, left("apply", -12)[1] - 6, "DJANGO_*", size=10.5, fill=MUTED, anchor="end", italic=True)
# smarter_settings feeds the settings modules and the runtime
sx, sy = right("settings", -30)
arrow([(sx, sy), (sx + 40, sy), (sx + 40, left("django", 30)[1]), left("django", 30)])
arrow([right("settings", 30), left("runtime", 60)])
# Django chain
arrow([bottom("django"), top("apply")])
arrow([bottom("apply"), top("runtime")])
# the overrides file, mounted locally
usb = bottom("overrides")
rx_ = BOXES["apply"][0] + BOXES["apply"][2]
uy_ = right("apply", 12)[1]
arrow([(usb[0], usb[1]), (usb[0], 752), (rx_ + 14, 752), (rx_ + 14, uy_), (rx_ + 2, uy_)], dashed=True)
text(
    620,
    746,
    "locally, overrides/ is mounted into each container, where apply_overrides reads it (④)",
    size=10.5,
    fill=MUTED,
    anchor="middle",
    italic=True,
)

# --- 5 · What each kind of pod receives ------------------------------------------------------------------
# One row per kind of pod (SERVICE_TYPE), from the Helm chart: smarter.podEnv and smarter.podKeys (the
# allowlists) and smarter.toolWorkerEnv in templates/_helpers.tpl, files/credentials.json (each credential's
# HeldBy kinds, from smarter.common.conf.credentials), and job-init.yaml, which alone mounts the bootstrap
# secrets. "own" marks a credential held in a narrower form: the tool workers' own Redis user, and the
# providers' api keys as files rather than variables. Keep it true when a kind, an allowlist or a HeldBy changes.
CRED_COLUMNS = [
    ("db_app", "Database", "password"),
    ("db_admin", "DB root,", "DB backup"),
    ("redis", "Redis", "password"),
    ("django", "Django key,", "Fernet key"),
    ("aws", "AWS", "key pair"),
    ("smtp", "SMTP", "login"),
    ("slack", "Slack bot", "token"),
    ("github", "GitHub", "token"),
    ("signin", "Sign-in,", "acct. manager"),
    ("admin", "Admin", "password"),
    ("providers", "Providers'", "api keys"),
]
EVERY = "all but others' credentials"
POD_ROWS = [
    ("api", "the app", EVERY, {"db_app", "redis", "django", "aws", "smtp", "github", "signin"}, {}),
    ("worker", "Celery", EVERY, {"db_app", "redis", "django", "aws", "smtp", "github"}, {}),
    ("worker-infrastructure", "Celery", EVERY, {"db_app", "redis", "django", "aws", "smtp"}, {}),
    (
        "job-init",
        "every deploy",
        EVERY,
        {"db_app", "db_admin", "redis", "django", "aws", "smtp", "slack", "admin"},
        {"providers": "files"},
    ),
    ("beat", "Celery beat", "its allowlist: database, queues", {"db_app", "redis"}, {}),
    ("job-migrate", "every deploy", "its allowlist: the database", {"db_app", "redis"}, {}),
    ("job-backup", "daily", "its allowlist: dump, S3, email", {"db_admin", "redis", "aws", "smtp", "slack"}, {}),
    ("bastion", "a shell", "its allowlist: four keys", {"db_admin", "aws"}, {}),
    ("worker-tools", "no database", "a short list of settings", set(), {"redis": "own user"}),
    ("worker-extensions", "no database", "a short list of settings", set(), {"redis": "own user"}),
]
TX, TW = 28, W - 56
KIND_W, SETTINGS_W = 196, 196
CX0 = TX + KIND_W + SETTINGS_W
CW = (TW - KIND_W - SETTINGS_W) / len(CRED_COLUMNS)
TY = 790
text(TX, TY, "5 · What each kind of pod receives", size=14, weight="bold", fill=BLUE)
out.append(f'<rect x="{TX}" y="{TY + 6}" width="{TW}" height="2" fill="{BLUE}" fill-opacity="0.35"/>')
text(
    TX,
    TY + 26,
    "each kind of pod reads its own Secret, <appName>-env-<pod>; the Docker Hub credentials reach no pod, "
    "only the image-pull Secret; the egress proxy gets no settings, and the Slack bot a Secret of its two tokens",
    size=11,
    fill=MUTED,
    italic=True,
)
HY = TY + 38
ROW_H = 24
TABLE_H = 44 + ROW_H * len(POD_ROWS)
out.append(f'<rect x="{TX}" y="{HY}" width="{TW}" height="{TABLE_H}" rx="9" fill="#FFFFFF" stroke="{LINE}"/>')
out.append(f'<path d="M{TX},{HY + 9} a9,9 0 0 1 9,-9 h{TW - 18} a9,9 0 0 1 9,9 v35 h-{TW} z" fill="#EAEEF2"/>')
text(TX + 12, HY + 27, "Kind of pod (SERVICE_TYPE)", size=11, weight="bold")
text(TX + KIND_W + 8, HY + 27, "Settings", size=11, weight="bold")
for i, (_key, first, second) in enumerate(CRED_COLUMNS):
    cx = CX0 + CW * i + CW / 2
    text(cx, HY + 19, first, size=10.5, weight="bold", anchor="middle")
    text(cx, HY + 34, second, size=10.5, weight="bold", anchor="middle")
for r, (kind, note, settings_text, holds, narrow) in enumerate(POD_ROWS):
    ry = HY + 44 + ROW_H * r
    if r % 2 and r < len(POD_ROWS) - 1:
        out.append(f'<rect x="{TX + 1}" y="{ry}" width="{TW - 2}" height="{ROW_H}" fill="#F6F8FA"/>')
    if r in (4, 8):
        out.append(f'<rect x="{TX + 1}" y="{ry}" width="{TW - 2}" height="1" fill="{LINE}"/>')
    out.append(
        f'<text x="{TX + 12}" y="{ry + 16}" font-family="SFMono-Regular, Menlo, Consolas, monospace" '
        f'font-size="10.5" fill="{INK}">{escape(kind)}</text>'
    )
    text(TX + KIND_W - 10, ry + 16, note, size=10.5, fill=MUTED, anchor="end", italic=True)
    text(TX + KIND_W + 8, ry + 16, settings_text, size=11)
    for i, (key, _first, _second) in enumerate(CRED_COLUMNS):
        cx = CX0 + CW * i + CW / 2
        cy_ = ry + ROW_H / 2
        if key in holds:
            out.append(f'<circle cx="{cx}" cy="{cy_}" r="5.5" fill="{GREEN}"/>')
        elif key in narrow:
            out.append(f'<circle cx="{cx - 24}" cy="{cy_}" r="5.5" fill="{BLUE}"/>')
            text(cx - 14, ry + 16, narrow[key], size=10.5, fill=BLUE)
        else:
            out.append(f'<circle cx="{cx}" cy="{cy_}" r="2" fill="{LINE}"/>')
LY = HY + TABLE_H + 20
out.append(f'<circle cx="{TX + 6}" cy="{LY - 4}" r="5.5" fill="{GREEN}"/>')
text(TX + 18, LY, "in its Secret", size=11, fill=MUTED)
out.append(f'<circle cx="{TX + 116}" cy="{LY - 4}" r="5.5" fill="{BLUE}"/>')
text(TX + 128, LY, "narrower: its own Redis user, or files rather than variables", size=11, fill=MUTED)
out.append(f'<circle cx="{TX + 486}" cy="{LY - 4}" r="2" fill="{LINE}"/>')
text(
    TX + 496,
    LY,
    "not given. Which pods hold each credential: credentials.json, from each setting's HeldBy",
    size=11,
    fill=MUTED,
)

# --- precedence and legend ---------------------------------------------------------------------------
PY = H - 84
out.append(f'<rect x="28" y="{PY}" width="{W - 56}" height="64" rx="9" fill="#FFFFFF" stroke="{LINE}"/>')
text(44, PY + 22, "Precedence, lowest to highest", size=12.5, weight="bold")
text(
    44,
    PY + 42,
    "smarter_settings:  the field's default  →  SMARTER_NAME  (AWS_*, GITHUB_TOKEN and DJANGO_SECRET_KEY keep their names)",
    size=11.5,
)
text(
    44,
    PY + 58,
    "Django:  ① base.py  →  ② base_aws.py  →  ③ the environment's module  →  ④ the overrides file  →  ⑤ DJANGO_* variables",
    size=11.5,
)
out.append(f'<path d="M{W - 250},{PY + 30} h34" stroke="{GREY}" stroke-width="1.6" marker-end="url(#head)"/>')
text(W - 208, PY + 34, "a value flows", size=11, fill=MUTED)
out.append(
    f'<path d="M{W - 250},{PY + 52} h34" stroke="{GREY}" stroke-width="1.6" stroke-dasharray="5 4" '
    'marker-end="url(#head)"/>'
)
text(W - 208, PY + 56, "a file, or an override", size=11, fill=MUTED)

out.append("</svg>")
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static/settings-data-flow.svg")
with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(out) + "\n")
