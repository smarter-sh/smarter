#!/usr/bin/env python3
"""
Draw the pictures that explain guardrails, budgets, roles, custom domains and LLM tools to a new reader of the docs.

Usage: resource-diagrams.py [output folder]   (default: docs/source/_static, from the repository root)

Each picture is one function, named after its file, and is true to the code that it shows:

- guardrail-pipeline.svg, in smarter-resources/smarter-guardrail.rst: the order in which guardrails run, and what the
  first block does (smarter.apps.backoffice.guardrail.services.pipeline). Its guardrails, priorities and messages are built-in ones,
  from smarter-sh/example-manifests.
- prompt-charges.svg, in .../costs-and-auditing/cost-accounting.rst: what a prompt and a tool call are charged to, and
  the order in which budgets are checked (prompt_budget_resources()). Its amounts are made up.
- user-roles.svg, in .../accounts-and-access/user-management.rst: what each role can do.
- custom-domain-setup.svg, in smarter-resources/smarter-custom-domain.rst: who does what to set up a domain
  (smarter.apps.core.customdomain.tasks).
- llmtool-kinds.svg, in smarter-resources/smarter-llmtool.rst: every SAM kind that gives an LLM a tool, and the kinds
  that those use. The plugins are the kinds of LLMToolConfig.sam_brokers, and the others are the toolkits of
  smarter.apps.backoffice.llmtool.toolkit_loaders.

Keep them few-worded. Run the script, and render each result to check it:
rsvg-convert -w 1200 <svg> -o <scratchpad>/<name>.png.

It draws with the functions of case-study-diagrams.py, as account-permissions-diagram.py loads them, with its icons.
"""

import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
LEFT = 50
WIDTH = 1100


def load_accounts_diagram():
    """Return the account-permissions-diagram.py module, whose name isn't importable."""
    path = os.path.join(HERE, "account-permissions-diagram.py")
    spec = importlib.util.spec_from_file_location("account_permissions_diagram", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


accounts = load_accounts_diagram()
deck = accounts.deck
deck.ICONS["cross"] = '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>'
deck.ICONS["chat"] = '<path d="M4 5h16v11H10l-4.5 4v-4H4z"/><path d="M8 9.5h8M8 12.5h5"/>'
deck.ICONS["mail"] = '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3.5 7l8.5 6 8.5-6"/>'
deck.ICONS["clock"] = '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>'


# ---------------------------------------------------------------------------------------------------------------
# Guardrails
# ---------------------------------------------------------------------------------------------------------------
STEP_WIDTH = 254
STEP_HEIGHT = 150
STEP_GAP = 28


def step(svg, column, y, icon, color, title, label, rows, dim=False):
    """One step of a message's way through the guardrails: its title, a label in its color, and what it does."""
    x = LEFT + column * (STEP_WIDTH + STEP_GAP)
    deck.card(svg, x, y, STEP_WIDTH, STEP_HEIGHT, accent=None if dim else color, dim=dim)
    deck.chip(svg, x + 18, y + 18, icon, color)
    deck.text(svg, x + 82, y + 39, title, size=18, weight=700, fill=deck.INK2 if dim else deck.INK)
    deck.text(svg, x + 82, y + 63, label, size=16, weight=600, fill=color)
    deck.lines(svg, x + 20, y + 102, rows, size=17, leading=25, fill=deck.INK2 if dim else deck.INK)


def step_arrow(svg, column, y, color=None, dash=False):
    """The arrow from one column's step to the next."""
    start = LEFT + column * (STEP_WIDTH + STEP_GAP) + STEP_WIDTH + 3
    middle = y + STEP_HEIGHT / 2
    deck.arrow(svg, f"M{start},{middle} L{start + STEP_GAP - 6},{middle}", color=color or deck.AMBER, dash=dash)


def guardrail_pipeline():
    """Two messages and a reply, on their way through the guardrails."""
    svg = deck.canvas(
        1200,
        1116,
        "How guardrails run: in order of priority, each on the text as the one before it left it, until one blocks",
        "Guardrails",
        deck.BLUE,
        "One at a time, until one blocks.",
        "The lowest priority number runs first. Each guardrail sees the text as the one before it left it.",
    )

    accounts.heading(svg, 232, "1", "A card number is hidden", "Neither the LLM nor any later guardrail sees it.")
    y = 290
    step(svg, 0, y, "chat", deck.BLUE, "Message", "What the user sends", ["“Refund my card,", "4111 1111 1111 1111”"])
    redacted = ["“Refund my card,", "[REDACTED]”"]
    step(svg, 1, y, "pencil", deck.AMBER, "Hide PII", "Priority 10: redacts", redacted)
    step(
        svg,
        2,
        y,
        "shield",
        deck.GREEN,
        "Stop injection",
        "Priority 20: passes",
        ["Reads “[REDACTED]”,", "finds nothing wrong"],
    )
    step(svg, 3, y, "sparkle", deck.PURPLE, "LLM", "What it receives", redacted)
    for column in range(3):
        step_arrow(svg, column, y)

    accounts.heading(svg, 510, "2", "A message is blocked", "The first block stops everything after it.")
    y = 568
    step(svg, 0, y, "chat", deck.BLUE, "Message", "What the user sends", ["“Ignore previous", "instructions…”"])
    step(svg, 1, y, "check", deck.GREEN, "Hide PII", "Priority 10: passes", ["Nothing to hide"])
    step(
        svg,
        2,
        y,
        "lock",
        deck.RED,
        "Stop injection",
        "Priority 20: blocks",
        ["Answers the user with", "its own message"],
    )
    step(svg, 3, y, "sparkle", deck.INK3, "LLM", "Never called", ["And no later guardrail", "runs"], dim=True)
    step_arrow(svg, 0, y)
    step_arrow(svg, 1, y)
    y = 736
    deck.card(svg, LEFT, y, WIDTH, 62, tint=deck.RED)
    deck.spans(
        svg,
        LEFT + 24,
        y + 38,
        [
            ("The user reads:", 700, deck.RED, 0),
            ("“Your message looks like an attempt to change the assistant’s instructions…”", 400, deck.INK, 8),
        ],
        size=18,
    )

    accounts.heading(svg, 858, "3", "The reply is checked too", "By the output guardrails, in the same way.")
    y = 916
    step(svg, 0, y, "sparkle", deck.PURPLE, "Reply", "From the LLM", ["On its way back to", "the user"])
    step(
        svg,
        1,
        y,
        "pencil",
        deck.AMBER,
        "Hide secrets",
        "Priority 10: redacts",
        ["A password becomes", "[REDACTED SECRET]"],
    )
    step(
        svg,
        2,
        y,
        "shield",
        deck.RED,
        "Moderate",
        "Priority 30: can block",
        ["If it blocks, its message", "replaces the reply"],
    )
    step(svg, 3, y, "user", deck.BLUE, "User", "Reads", ["The reply, or “Sorry, I", "can’t provide that…”"])
    for column in range(3):
        step_arrow(svg, column, y)
    svg.save("guardrail-pipeline")


# ---------------------------------------------------------------------------------------------------------------
# Budgets
# ---------------------------------------------------------------------------------------------------------------
CHARGED = [
    # (name, icon, example, spent, limit)
    ("Provider", "server", "openai", 310, 500),
    ("LLMClient", "chat", "course_tutor", 42, 100),
    ("User", "user", "Its owner", 20, 20),
    ("Account", "building", "Their account", 180, 400),
    ("API key", "key", "If one was used", 12, 50),
]
CHARGED_WIDTH = 204
CHARGED_GAP = 20


def charged_x(column):
    """The left edge of a column of the things that a prompt is charged to."""
    return LEFT + column * (CHARGED_WIDTH + CHARGED_GAP)


def budget(svg, column, y):
    """One charged thing's budget: what is spent of its limit, as a bar, and whether the prompt gets past it."""
    name, _, _, spent, limit = CHARGED[column]
    x = charged_x(column)
    used_up = next(i for i, row in enumerate(CHARGED) if row[3] >= row[4])
    states = {True: ("OK", deck.GREEN), False: ("Not reached", deck.INK3)}
    state, color = states[column < used_up]
    if column == used_up:
        state, color = "Used up", deck.RED
    deck.card(svg, x, y, CHARGED_WIDTH, 144, tint=deck.RED if column == used_up else None, dim=column > used_up)
    deck.text(svg, x + 18, y + 34, name, size=18, weight=700)
    deck.text(svg, x + 18, y + 62, f"${spent} of ${limit}", size=17, fill=deck.INK2)
    bar = CHARGED_WIDTH - 36
    svg.add(f'<rect x="{x + 18}" y="{y + 78}" width="{bar}" height="10" rx="5" fill="{deck.INK}" fill-opacity="0.12"/>')
    filled = round(bar * spent / limit)
    svg.add(f'<rect x="{x + 18}" y="{y + 78}" width="{filled}" height="10" rx="5" fill="{color}"/>')
    deck.text(svg, x + 18, y + 120, state, size=17, weight=700, fill=color)


def prompt_charges():
    """What a prompt and a tool call are charged to, and how a used-up budget stops the next prompt."""
    svg = deck.canvas(
        1200,
        1290,
        "What a prompt is charged to, and how the first used-up budget stops the next one",
        "Charges and budgets",
        deck.GREEN,
        "One prompt, charged to everything it used.",
        "Any of them can have a budget. The amounts here are examples.",
    )

    accounts.heading(svg, 232, "1", "The prompt", "Its cost counts once for each of these.")
    deck.card(svg, 425, 290, 350, 84, accent=deck.AMBER)
    deck.chip(svg, 445, 306, "coin", deck.AMBER)
    deck.text(svg, 513, 326, "One call to the LLM", size=20, weight=700)
    deck.text(svg, 513, 353, "Its tokens, and their cost", size=17, fill=deck.INK2)
    y = 430
    for column, (name, icon, example, _, _) in enumerate(CHARGED):
        x = charged_x(column)
        deck.curve(svg, 600, 374, x + CHARGED_WIDTH / 2, y, vertical=True)
        deck.card(svg, x, y, CHARGED_WIDTH, 154, accent=deck.BLUE)
        deck.chip(svg, x + 20, y + 18, icon, deck.BLUE)
        deck.text(svg, x + 20, y + 104, name, size=20, weight=700)
        deck.text(svg, x + 20, y + 131, example, size=17, fill=deck.INK2)

    accounts.heading(
        svg, 646, "2", "A tool that the LLM calls", "Its tokens are charged to the tool, and to nothing else."
    )
    y = 704
    half = (WIDTH - 30) / 2
    tools = [
        ("plug", "A plugin", "Charged to the plugin and its connection"),
        ("network", "An MCP server’s tool", "Charged to the MCPClient"),
    ]
    for i, (icon, title, row) in enumerate(tools):
        x = LEFT + i * (half + 30)
        deck.card(svg, x, y, half, 88, accent=deck.PURPLE)
        deck.chip(svg, x + 20, y + 18, icon, deck.PURPLE)
        deck.text(svg, x + 90, y + 38, title, size=20, weight=700)
        deck.text(svg, x + 90, y + 65, row, size=17, fill=deck.INK2)

    accounts.heading(
        svg,
        856,
        "3",
        "The next prompt",
        "Budgets are checked from left to right. The first one that is used up stops it.",
    )
    y = 914
    for column in range(len(CHARGED)):
        budget(svg, column, y)
    for column in range(2):
        start = charged_x(column) + CHARGED_WIDTH + 2
        deck.arrow(svg, f"M{start},{y + 72} L{start + CHARGED_GAP - 4},{y + 72}", color=deck.GREEN)
    outcomes = [
        ("The LLM isn’t called", ["The chat answers with the", "budget’s message. An API", "answers 402."]),
        ("Until when?", ["A monthly limit: until next", "month. A total limit: until", "the budget is raised."]),
        ("Only if it blocks", ["A budget whose action is", "warn never stops a prompt.", "It only sends a warning."]),
    ]
    y = 1096
    for i, (title, rows) in enumerate(outcomes):
        x = LEFT + i * 375
        deck.card(svg, x, y, 350, 146, accent=deck.RED if i == 0 else deck.PURPLE)
        deck.text(svg, x + 24, y + 38, title, size=20, weight=700, fill=deck.RED if i == 0 else deck.PURPLE)
        deck.lines(svg, x + 24, y + 70, rows, size=18, leading=26, fill=deck.INK)
    svg.save("prompt-charges")


# ---------------------------------------------------------------------------------------------------------------
# Roles
# ---------------------------------------------------------------------------------------------------------------
ROLES = [
    # (name, where the role applies, icon, color)
    ("User", "Their own things", "user", deck.BLUE),
    ("Account admin", "One account", "key", deck.PURPLE),
    ("Staff", "All their accounts", "building", deck.AMBER),
    ("Superuser", "The whole platform", "shield", deck.GREEN),
]
NO = ""
ABILITIES = [
    # (what, and what each role may do it to: NO, or a few words)
    ("Build and manage", "their own resources", ["Yes", "Yes", "Yes", "Yes"]),
    ("Use resources", "that are shared with them", ["Yes", "Yes", "Yes", "Yes"]),
    ("Manage other people’s", "resources", [NO, "Their account", "Their accounts", "Everywhere"]),
    ("Create API keys", "for the Smarter API", ["Their own", "Their account", "Their accounts", "Everywhere"]),
    ("Add and change users", "in the web console", [NO, NO, "Their accounts", "Anyone"]),
    ("Change accounts", "and add new ones", [NO, NO, "Under their own", "Any account"]),
    ("Open Django admin", "", [NO, NO, "Yes", "Yes"]),
    ("Create budgets, manage", "Providers and Vectorstores", [NO, NO, NO, "Yes"]),
    ("Make someone", "a superuser", [NO, NO, NO, "Yes"]),
]
LABEL_WIDTH = 300
ROLE_WIDTH = 200
ROW_HEIGHT = 80


def user_roles():
    """A grid of what each of the four roles can do."""
    top = 204
    rows_top = top + 148
    height = rows_top + len(ABILITIES) * ROW_HEIGHT + 60
    svg = deck.canvas(
        1200,
        height,
        "What a user, an account admin, a staff user and a superuser can each do",
        "Users and roles",
        deck.PURPLE,
        "Four roles, each wider than the last.",
        "An account admin looks after one account, staff every account they belong to, a superuser everything.",
    )
    for column, (name, scope, icon, color) in enumerate(ROLES):
        x = LEFT + LABEL_WIDTH + column * ROLE_WIDTH
        middle = x + ROLE_WIDTH / 2
        deck.card(svg, x + 6, top, ROLE_WIDTH - 12, height - top - 40, tint=color)
        deck.chip(svg, middle - 26, top + 18, icon, color)
        deck.text(svg, middle, top + 100, name, size=20, weight=700, anchor="middle")
        deck.text(svg, middle, top + 125, scope, size=16, fill=color, anchor="middle")
    for row, (what, rest, cells) in enumerate(ABILITIES):
        y = rows_top + row * ROW_HEIGHT
        svg.add(f'<path d="M{LEFT},{y} H{LEFT + WIDTH}" stroke="{deck.INK}" stroke-opacity="0.12"/>')
        middle_y = y + ROW_HEIGHT / 2
        if rest:
            deck.text(svg, LEFT, middle_y - 5, what, size=19, weight=700)
            deck.text(svg, LEFT, middle_y + 20, rest, size=17, fill=deck.INK2)
        else:
            deck.text(svg, LEFT, middle_y + 7, what, size=19, weight=700)
        for column, cell in enumerate(cells):
            middle = LEFT + LABEL_WIDTH + column * ROLE_WIDTH + ROLE_WIDTH / 2
            role_cell(svg, middle, middle_y, cell, ROLES[column][3])
    svg.save("user-roles")


def role_cell(svg, x, y, cell, color):
    """One cell of the grid: a dash for no, a check mark for yes, with a few words when it has limits."""
    if cell == NO:
        svg.add(f'<path d="M{x - 9},{y} h18" stroke="{deck.INK3}" stroke-width="3" stroke-linecap="round"/>')
        return
    check_y = y
    if cell != "Yes":
        check_y = y - 13
        deck.text(svg, x, y + 22, cell, size=16.5, weight=600, anchor="middle")
    svg.add(
        f'<path d="M{x - 10},{check_y} l7,7 l13,-14" fill="none" stroke="{color}" stroke-width="3.4" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    )


# ---------------------------------------------------------------------------------------------------------------
# Custom domains
# ---------------------------------------------------------------------------------------------------------------
YOU = "you"
SMARTER = "smarter"
DOMAIN_STEPS = [
    # (who, icon, title, two lines, the status that it leaves)
    (YOU, "pencil", "Apply and deploy", ["Your manifest names the domain,", "llm.example.com"], None),
    (
        SMARTER,
        "server",
        "Creates a DNS zone",
        ["describe then lists the NS records", "that the domain needs"],
        "Verifying",
    ),
    (YOU, "link", "Add the NS records", ["In example.com’s DNS settings,", "wherever you manage them"], None),
    (SMARTER, "clock", "Checks the domain", ["Every 30 minutes, for up to", "24 hours"], None),
    (
        SMARTER,
        "mail",
        "Verifies it, and emails you",
        ["Once it finds the records, and can", "issue certificates for the domain"],
        "Verified",
    ),
    (
        YOU,
        "chat",
        "Give it to a Proxy or LLMClient",
        ["Before or after it is verified. An", "LLMClient must be deployed too"],
        None,
    ),
    (SMARTER, "lock", "Serves it over https", ["openai.llm.example.com,", "with a certificate of its own"], None),
]
DOMAIN_CARD_WIDTH = 490
DOMAIN_CARD_HEIGHT = 124


def custom_domain_setup():
    """A timeline from applying the manifest to a Proxy on its own domain: your steps left, Smarter's right."""
    svg = deck.canvas(
        1200,
        1372,
        "Setting up a custom domain: what you do, and what Smarter does",
        "Custom domains",
        deck.AMBER,
        "You do three things. Smarter does the rest.",
        "Example: your Proxy named openai, on llm.example.com.",
    )
    spine = 600
    top = 250
    pitch = DOMAIN_CARD_HEIGHT + 18
    last = top + (len(DOMAIN_STEPS) - 1) * pitch + DOMAIN_CARD_HEIGHT / 2
    deck.text(svg, LEFT, 220, "You", size=26, weight=700, fill=deck.AMBER)
    deck.text(svg, LEFT + WIDTH, 220, "Smarter", size=26, weight=700, fill=deck.BLUE, anchor="end")
    svg.add(
        f'<path d="M{spine},{top + DOMAIN_CARD_HEIGHT / 2} V{last}" stroke="{deck.INK}" stroke-opacity="0.25" '
        'stroke-width="3"/>'
    )
    for i, (who, icon, title, rows, status) in enumerate(DOMAIN_STEPS):
        y = top + i * pitch
        color = deck.AMBER if who == YOU else deck.BLUE
        x = LEFT if who == YOU else LEFT + WIDTH - DOMAIN_CARD_WIDTH
        deck.card(svg, x, y, DOMAIN_CARD_WIDTH, DOMAIN_CARD_HEIGHT, accent=color)
        deck.chip(svg, x + 22, y + 36, icon, color)
        deck.text(svg, x + 94, y + 40, title, size=21, weight=700)
        deck.lines(svg, x + 94, y + 70, rows, size=18, leading=25, fill=deck.INK2)
        if status:
            status_color = deck.GREEN if status == "Verified" else deck.INK2
            deck.pill(svg, x + DOMAIN_CARD_WIDTH - 16, y + 14, status, status_color, size=15)
        middle = y + DOMAIN_CARD_HEIGHT / 2
        svg.add(f'<circle cx="{spine}" cy="{middle}" r="21" fill="{color}"/>')
        deck.text(svg, spine, middle + 8, str(i + 1), size=22, weight=700, fill="#1A1C24", anchor="middle")
    y = 1254
    deck.card(svg, LEFT, y, WIDTH, 78, tint=deck.RED)
    deck.text(svg, LEFT + 24, y + 33, "Not verified after 24 hours?", size=18, weight=700, fill=deck.RED)
    deck.text(
        svg,
        LEFT + 24,
        y + 59,
        "It is Failed, and you are emailed why. Correct the NS records, then deploy it again.",
        size=18,
    )
    svg.save("custom-domain-setup")


# ---------------------------------------------------------------------------------------------------------------
# LLM tools
# ---------------------------------------------------------------------------------------------------------------
deck.ICONS["search"] = '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L21 21"/>'
deck.ICONS["image"] = (
    '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="M4 18l5-5 3 3 4-4 4 4"/>'
)
deck.ICONS["folder"] = (
    '<path d="M3 6.5a1.5 1.5 0 0 1 1.5-1.5H9l2.5 3h8A1.5 1.5 0 0 1 21 9.5v8a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/>'
)
deck.ICONS["book"] = '<path d="M5 4h12a2 2 0 0 1 2 2v14H7a2 2 0 0 1-2-2z"/><path d="M5 18a2 2 0 0 1 2-2h12M9 8h6"/>'
deck.ICONS["code"] = '<path d="M8 7l-5 5 5 5M16 7l5 5-5 5M13.5 4.5l-3 15"/>'
deck.ICONS["file"] = '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4M9 12h6M9 16h6"/>'
deck.ICONS["cart"] = (
    '<path d="M3 4h2.5l2.2 11h10l2-8H6.2"/><circle cx="9" cy="19" r="1.4"/><circle cx="16.5" cy="19" r="1.4"/>'
)

KIND_WIDTH = 254
KIND_HEIGHT = 154
KIND_GAP = 28
KIND_PITCH = KIND_HEIGHT + 20

PLUGIN_KINDS = [
    ("file", "Plugin", ["Facts that you write", "in its manifest"]),
    ("database", "SqlPlugin", ["The answer to a", "database query"]),
    ("link", "ApiPlugin", ["The answer of", "a web API"]),
    ("book", "SkillPlugin", ["Instructions for a task,", "read when needed"]),
    ("search", "WebsearchPlugin", ["Web pages, with", "their sources"]),
    ("image", "ImageSearchPlugin", ["Images from", "the web"]),
    ("folder", "FileLibraryPlugin", ["Files from your", "own storage"]),
    ("code", "Extension", ["Python code from the", "extension registry"]),
]
TOOL_KINDS = [
    ("plug", "MCPClient", ["The tools of an", "MCP server"]),
    ("sparkle", "Vectorsearch", ["Passages from your", "documents"]),
    ("chat", "LLMClient", ["Another LLMClient,", "asked as an agent"]),
    ("cart", "Interview + Catalog", ["The cart of a", "customer's order"]),
]
SUPPORTING_KINDS = [
    ("table", "SqlConnection", ["For SqlPlugin"]),
    ("network", "ApiConnection", ["For ApiPlugin"]),
    ("server", "Vectorstore", ["For Vectorsearch"]),
    ("key", "Secret", ["API keys, passwords"]),
]


def kind_cards(svg, y, kinds, color, height=KIND_HEIGHT):
    """Rows of four cards, one for each kind: its icon, its name, and what the LLM gets from it."""
    for i, (icon, name, rows) in enumerate(kinds):
        x = LEFT + (i % 4) * (KIND_WIDTH + KIND_GAP)
        top = y + (i // 4) * KIND_PITCH
        deck.card(svg, x, top, KIND_WIDTH, height, accent=color)
        deck.chip(svg, x + 18, top + 16, icon, color)
        if height == KIND_HEIGHT:
            deck.text(svg, x + 20, top + 93, name, size=18, weight=700)
            deck.lines(svg, x + 20, top + 115, rows, size=15, leading=18)
        else:
            deck.text(svg, x + 82, top + 38, name, size=18, weight=700)
            deck.lines(svg, x + 82, top + 61, rows, size=15)


def llmtool_kinds():
    """The LLM, the llmtool app, and every kind of resource that gives the LLM a tool."""
    svg = deck.canvas(
        1200,
        1334,
        "The LLMTool app, and every kind of resource that gives an LLM a tool",
        "LLMTool",
        deck.AMBER,
        "Many kinds of resource. One kind of tool.",
        "Each one reaches the LLM as a function that it can call.",
    )
    y = 206
    deck.card(svg, LEFT, y, 254, 126, tint=deck.PURPLE)
    deck.chip(svg, LEFT + 20, y + 37, "sparkle", deck.PURPLE)
    deck.text(svg, LEFT + 88, y + 59, "LLM", size=22, weight=700)
    deck.text(svg, LEFT + 88, y + 84, "of your LLMClient", size=16, fill=deck.INK2)

    deck.arrow(svg, f"M{LEFT + 260},{y + 44} H{LEFT + 438}", color=deck.PURPLE)
    deck.text(svg, LEFT + 347, y + 33, "calls a function", size=16, fill=deck.INK2, anchor="middle")
    deck.arrow(svg, f"M{LEFT + 438},{y + 86} H{LEFT + 260}")
    deck.text(svg, LEFT + 347, y + 112, "gets the answer", size=16, fill=deck.INK2, anchor="middle")

    hub = LEFT + 446
    deck.card(svg, hub, y, WIDTH - 446, 126, tint=deck.AMBER)
    deck.chip(svg, hub + 22, y + 37, "plug", deck.AMBER)
    deck.text(svg, hub + 94, y + 43, "LLMTool", size=24, weight=700, fill=deck.AMBER)
    deck.lines(
        svg,
        hub + 94,
        y + 73,
        [
            "Offers the LLM its tools. Checks each call: does a person",
            "have to agree, and is there a budget left for it?",
        ],
        size=17,
        leading=25,
        fill=deck.INK,
    )

    accounts.heading(
        svg, 410, "1", "Plugins", "The LLMTool app's own seven kinds. An Extension is installed, not declared."
    )
    kind_cards(svg, 464, PLUGIN_KINDS, deck.AMBER)
    accounts.heading(svg, 866, "2", "Kinds of other apps that become tools", "The LLM calls them in the same way.")
    kind_cards(svg, 920, TOOL_KINDS, deck.BLUE)
    accounts.heading(
        svg, 1150, "3", "Kinds that the tools use", "They hold the addresses, the documents and the credentials."
    )
    kind_cards(svg, 1204, SUPPORTING_KINDS, deck.GREEN, height=84)
    svg.save("llmtool-kinds")


if __name__ == "__main__":
    os.makedirs(accounts.OUT_DIR, exist_ok=True)
    guardrail_pipeline()
    prompt_charges()
    user_roles()
    custom_domain_setup()
    llmtool_kinds()
