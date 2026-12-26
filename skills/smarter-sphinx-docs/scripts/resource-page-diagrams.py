#!/usr/bin/env python3
"""
Draw the illustrations at the top of the front-office and back-office apps' pages, docs/source/_static/resources/*.svg.

Usage: resource-page-diagrams.py [output folder]   (default: the folder above, from the repository root)

Each illustration answers the question with which a reader opens the page: what is this for? Each one is a function with
its words in lists, and is named after its file:

- hub() draws llmclient, api, connection, mcpclient, mcpserver and provider: what a resource joins, and what it adds.
- chat_and_store() draws database and file-store: a conversation, and what the app keeps of it.
- app_builder(), catalog(), interview(), guardrail(), orchestrator(), prompt() and visitor() draw one each.

The Proxy's page has pictures of its own, which proxy-diagrams.py draws.

The pages show them at about 60% of their size, near the top, so keep them wider than they are tall. Run the script, and
render the results to check them:
rsvg-convert -w 1200 docs/source/_static/resources/guardrail.svg -o <scratchpad>/guardrail.png.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "../../.."))

# landing-page-diagrams.py has heading() and bubble(), and loads the drawing functions, the icons and the colors of
# proxy-diagrams.py as its "draw". Its name has hyphens, so an import statement can't load it.
_spec = importlib.util.spec_from_file_location("landing", os.path.join(HERE, "landing-page-diagrams.py"))
assert _spec is not None and _spec.loader is not None
landing = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(landing)
draw = landing.draw
draw.OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static/resources")

WHITE = landing.WHITE
PALE_BLUE = landing.PALE_BLUE
LINE = "#8FA3CC"
RULE = "#C9D1DF"

# the three LLMClients in each graph of the Orchestrator's picture
NODE_COLORS = (draw.ORANGE, draw.TEAL, draw.BLUE)


def card(svg, x, y, width, height, fill=draw.PAPER, stroke=None, radius=16):
    """A rounded rectangle, with an outline if stroke is a color."""
    outline = f' stroke="{stroke}" stroke-width="3"' if stroke else ""
    svg.add(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="{radius}" fill="{fill}"{outline}/>')


def arrow(svg, x1, y1, x2, y2, color=LINE, width=7):
    """A horizontal or vertical arrow, from the first point to the second."""
    if y1 == y2:
        step = 14 if x2 > x1 else -14
        draw.track(svg, [(x1, y1), (x2 - step, y1)], color, width=width)
        svg.add(f'<path d="M{x2 - step},{y1 - 13} L{x2},{y1} L{x2 - step},{y1 + 13} z" fill="{color}"/>')
    else:
        step = 14 if y2 > y1 else -14
        draw.track(svg, [(x1, y1), (x1, y2 - step)], color, width=width)
        svg.add(f'<path d="M{x1 - 13},{y2 - step} L{x1},{y2} L{x1 + 13},{y2 - step} z" fill="{color}"/>')


def footer(svg, y, content):
    """The sentence at the picture's bottom that says why it matters."""
    svg.add(f'<rect x="0" y="{y}" width="1200" height="56" rx="28" fill="{draw.PAPER}"/>')
    draw.text(svg, 600, y + 36, content, size=21, weight=700, anchor="middle")


def centered_mono(svg, x, y, content, size=17, fill="#2558BF"):
    """A resource's name, centered on x."""
    half_width = len(content) * size * 0.602 / 2
    draw.mono(svg, f"{x - half_width:.0f}", y, content, size=size, fill=fill)


def window(svg, x, y, width, height, title):
    """A chat window, whose title bar has a title."""
    card(svg, x + 2, y, width - 4, height, fill=WHITE, stroke=draw.NAVY, radius=18)
    svg.add(
        f'<path d="M{x + 2},{y + 50} v-32 a18,18 0 0 1 18,-18 h{width - 40} a18,18 0 0 1 18,18 v32 z" '
        f'fill="{draw.NAVY}"/>'
    )
    draw.text(svg, x + 24, y + 33, title, size=20, weight=600, fill=WHITE)


def chat(svg, x, y, width, messages):
    """The messages of a chat: a person's on the right, and the assistant's on the left."""
    for is_person, rows in messages:
        longest = max(len(row) for row in rows)
        bubble_width = round(longest * 9.9 + 44)
        left = x + width - 20 - bubble_width if is_person else x + 20
        fill = draw.BLUE if is_person else draw.PAPER
        landing.bubble(svg, left, y, bubble_width, rows, fill, WHITE if is_person else draw.NAVY)
        y += 24 + 27 * len(rows) + 14


def spoken(messages):
    """A chat's messages as text, for the picture's description."""
    said = []
    for is_person, rows in messages:
        said.append(f"{'The person' if is_person else 'The assistant'}: {' '.join(rows)}")
    return " ".join(said)


# ---------------------------------------------------------------------------------------------------------------
# A resource between what uses it and what it reaches
# ---------------------------------------------------------------------------------------------------------------
def hub(name, claim, left, center, right, reason):
    """
    A resource in the middle, with a line from each thing on its left and to each thing on its right.

    left and right are lists of (icon, color, title, detail). center is the resource's name, and what it does, in lines.
    """
    title, duties = center
    svg = draw.Svg(
        1200,
        560,
        claim,
        f"On the left: {'; '.join(f'{row[2]}, {row[3]}' for row in left)}. In the middle, {title}: "
        f"{'; '.join(duties)}. On the right: {'; '.join(f'{row[2]}, {row[3]}' for row in right)}. {reason}.",
    )
    landing.heading(svg, claim)
    middle = 278
    for rows, disc_x, edge_x, text_x, anchor in (
        (left, 338, 450, 288, "end"),
        (right, 862, 750, 912, "start"),
    ):
        spacing = 370 / len(rows)
        for index, (icon, color, row_title, detail) in enumerate(rows):
            y = round(middle + (index - (len(rows) - 1) / 2) * spacing)
            lane = round(middle + (index - (len(rows) - 1) / 2) * 44)
            bend = (disc_x + edge_x) / 2
            draw.track(svg, [(disc_x, y), (bend, y), (edge_x, lane)], color, width=8)
            svg.add(f'<circle cx="{disc_x}" cy="{y}" r="38" fill="{WHITE}"/>')
            draw.icon_disc(svg, disc_x, y, icon, color, r=32)
            draw.text(svg, text_x, y - 3, row_title, size=22, weight=700, anchor=anchor)
            draw.text(svg, text_x, y + 23, detail, size=18.5, fill=draw.INK2, anchor=anchor)
    card(svg, 442, 88, 316, 380, fill=draw.NAVY, radius=20)
    draw.text(svg, 600, 142, title, size=29, weight=700, fill=WHITE, anchor="middle")
    svg.add('<rect x="482" y="164" width="236" height="2" fill="#4A5B80"/>')
    duty_spacing = 270 / len(duties)
    for index, duty in enumerate(duties):
        y = round(180 + (index + 0.5) * duty_spacing)
        svg.add(
            f'<path d="M470,{y - 6} l5,5 l10,-11" fill="none" stroke="#FFC47A" stroke-width="3.5" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )
        draw.text(svg, 498, y, duty, size=19.5, fill=WHITE)
    footer(svg, 498, reason)
    svg.save(name)


def llmclient():
    """The parts of an LLMClient, and where people use it."""
    hub(
        "llmclient",
        "A model becomes an application",
        [
            ("chip", draw.ORANGE, "A model", "from any Provider"),
            ("document", draw.YELLOW, "Instructions", "in your own words"),
            ("database", draw.BLUE, "Tools and data", "Plugins, MCPClients"),
            ("shield", draw.TEAL, "Rules", "Guardrails, Budgets"),
        ],
        ("LLMClient", ["Runs the conversation", "Calls the tools", "Applies the rules", "Records every answer"]),
        [
            ("laptop", draw.NAVY, "The workbench", "while you build it"),
            ("globe", draw.NAVY, "Its own web address", "once you deploy it"),
            ("chat", draw.NAVY, "Your website", "WordPress, Shopify, ..."),
            ("code", draw.NAVY, "Your own software", "through the API"),
        ],
        "One short manifest brings all of the parts together",
    )


def api():
    """Who calls the API, and what they operate with it."""
    hub(
        "api",
        "One API operates the whole platform",
        [
            ("laptop", draw.ORANGE, "The smarter CLI", "at a terminal"),
            ("code", draw.BLUE, "The SDKs", "Python, Node.js and Go"),
            ("document", draw.TEAL, "VS Code", "manifests in the editor"),
            ("branch", draw.YELLOW, "Your pipelines", "apply on every merge"),
        ],
        (
            "Smarter API",
            ["Knows who is calling", "Checks what they may do", "Validates each manifest", "Records every request"],
        ),
        [
            ("chat", draw.NAVY, "Applications", "LLMClient, Interview"),
            ("chip", draw.NAVY, "Models and tools", "Provider, MCPClient"),
            ("shield", draw.NAVY, "Rules", "Guardrail, Budget"),
            ("bars", draw.NAVY, "Records", "journal, logs, reports"),
        ],
        "One OpenAPI document describes it, and every platform serves its own copy",
    )


def connection():
    """The applications that share a Connection, and the systems that it reaches."""
    hub(
        "connection",
        "Describe a system once, and use it by name",
        [
            ("chat", draw.ORANGE, "Sales assistant", "through a SqlPlugin"),
            ("chat", draw.TEAL, "Support assistant", "through a SqlPlugin"),
            ("cart", draw.BLUE, "Order tracker", "through an ApiPlugin"),
        ],
        ("Connection", ["Where the system is", "How to sign in", "How long to wait", "A Secret for its password"]),
        [
            ("database", draw.NAVY, "Your database", "with a SqlConnection"),
            ("globe", draw.NAVY, "Your REST API", "with an ApiConnection"),
        ],
        "When the system moves or its password changes, you change it here, for every application",
    )


def mcpclient():
    """The LLMClients that share an MCPClient's tools, and the servers that offer them."""
    hub(
        "mcpclient",
        "The tools of any MCP server, under your rules",
        [
            ("chat", draw.ORANGE, "Support assistant", "opens an issue"),
            ("code", draw.BLUE, "Developer assistant", "searches the code"),
            ("document", draw.TEAL, "Research assistant", "reads the docs"),
        ],
        (
            "MCPClient",
            [
                "Offers the tools you allow",
                "Signs in with a Secret",
                "Spots a changed tool",
                "Asks before a risky call",
            ],
        ),
        [
            ("branch", draw.NAVY, "GitHub", "issues and code"),
            ("document", draw.NAVY, "Microsoft Learn", "documentation"),
            ("globe", draw.NAVY, "DeepWiki", "open-source projects"),
            ("plus", draw.NAVY, "Your own", "any other MCP server"),
        ],
        "Connect a server once, and every assistant that you choose can use it",
    )


def mcpserver():
    """The agents that call Smarter's MCPServer, and what its tools do."""
    hub(
        "mcpserver",
        "Smarter's own knowledge, for your AI agents",
        [
            ("code", draw.ORANGE, "Claude Code", "in your terminal"),
            ("laptop", draw.BLUE, "Your editor", "or any MCP client"),
            ("chat", draw.TEAL, "Smarter assistants", "built into the platform"),
        ],
        (
            "MCPServer",
            ["Reads the current source", "Links to what it found", "Limits each caller", "Keeps staff tools apart"],
        ),
        [
            ("document", draw.NAVY, "Search the docs", "code and blog, too"),
            ("shield", draw.NAVY, "Check a manifest", "before you apply it"),
            ("branch", draw.NAVY, "Work on GitHub", "issues, pull requests"),
            ("gauge", draw.RED, "Find a fault", "for the platform's staff"),
        ],
        "An agent that writes a manifest can look up the rules, then check its own work",
    )


def provider():
    """The companies that offer models, the checks that each model passes, and who may use it."""
    hub(
        "provider",
        "Each model is tested before you build on it",
        [
            ("chip", draw.TEAL, "OpenAI", "GPT models"),
            ("chip", draw.ORANGE, "Anthropic", "Claude models"),
            ("chip", draw.BLUE, "Google", "Gemini models"),
            ("plus", draw.YELLOW, "Any other", "a company, or your own"),
        ],
        ("Provider", ["Does it answer?", "Does it stream?", "Can it call tools?", "Can it read images?"]),
        [
            ("people", draw.NAVY, "Every account", "may use its models"),
            ("chat", draw.NAVY, "Every LLMClient", "names the one it wants"),
            ("bars", draw.NAVY, "Every call", "counted, with its cost"),
        ],
        "Smarter repeats the tests, so a model that stops working is noticed",
    )


# ---------------------------------------------------------------------------------------------------------------
# A conversation, and what the app keeps of it
# ---------------------------------------------------------------------------------------------------------------
def features(svg, y, items):
    """Four things that come with a resource, side by side, on a dark band."""
    svg.add(f'<rect x="0" y="{y}" width="1200" height="148" rx="18" fill="{draw.NAVY}"/>')
    for index, (icon, color, title, detail) in enumerate(items):
        x = 24 + index * 296
        draw.icon_disc(svg, x + 30, y + 74, icon, color, r=27)
        draw.text(svg, x + 70, y + 54, title, size=21, weight=700, fill=WHITE)
        draw.lines(svg, x + 70, y + 82, detail, size=18, leading=24, fill=PALE_BLUE)


def chat_and_store(name, claim, title, messages, store, items):
    """A conversation, an arrow, what the app keeps, and what comes with it.

    store(svg) draws what it keeps.
    """
    kept = store(None)
    svg = draw.Svg(
        1200,
        590,
        claim,
        f"{spoken(messages)} {kept} " + " ".join(f"{feature}: {' '.join(detail)}." for _, _, feature, detail in items),
    )
    landing.heading(svg, claim)
    window(svg, 0, 70, 470, 346, title)
    chat(svg, 0, 140, 470, messages)
    arrow(svg, 494, 243, 566, 243)
    store(svg)
    features(svg, 442, items)
    svg.save(name)


def database():
    """A booking, the row that it becomes, and what comes with the database."""
    rows = [("Fri 09:30", "James Chen"), ("Fri 10:00", "Maria Lopez"), ("Fri 11:00", "Anika Singh")]

    def store(svg):
        if svg is None:
            return "The app's table of appointments now has a row for Friday at 10:00, Maria Lopez."
        card(svg, 590, 72, 608, 342, fill=WHITE, stroke=RULE)
        draw.icon_disc(svg, 634, 116, "database", draw.BLUE, r=24)
        draw.mono(svg, 672, 123, "appointments", size=21)
        draw.text(svg, 626, 184, "Time", size=18.5, fill=draw.INK2)
        draw.text(svg, 836, 184, "Patient", size=18.5, fill=draw.INK2)
        for index, (time, patient) in enumerate(rows):
            y = 202 + index * 64
            is_new = index == 1
            card(svg, 610, y, 568, 54, fill="#FFF1DE" if is_new else draw.PAPER, radius=10)
            weight = 700 if is_new else 400
            draw.text(svg, 626, y + 35, time, size=21, weight=weight)
            draw.text(svg, 836, y + 35, patient, size=21, weight=weight)
            if is_new:
                draw.text(svg, 1160, y + 35, "new", size=19, weight=700, fill=draw.RED, anchor="end")
        return ""

    chat_and_store(
        "database",
        "A place for your app to remember things",
        "Clinic assistant",
        [
            (True, ["Is Friday at 10 free?"]),
            (False, ["It is. What is your name?"]),
            (True, ["Maria Lopez"]),
            (False, ["You're booked, Maria."]),
        ],
        store,
        [
            ("lock", draw.TEAL, "Its own database", ["Shared with no", "other application"]),
            ("gauge", draw.ORANGE, "A size limit", ["Smarter warns you", "at 80% full"]),
            ("shield", draw.BLUE, "Nightly backups", ["Smarter makes them", "by itself"]),
            ("document", draw.YELLOW, "An end date", ["You choose when the", "data is deleted"]),
        ],
    )


def file_store():
    """A visit written up, the file that it becomes, and what comes with the folder."""
    files = [("visit-2026-12-18.md", False), ("visit-2026-12-19.md", False), ("visit-2026-12-22.md", True)]

    def store(svg):
        if svg is None:
            return "The app's private folder now has a new file, visit-2026-12-22.md."
        svg.add(
            f'<path d="M590,398 v-310 a16,16 0 0 1 16,-16 h180 l26,34 h370 a16,16 0 0 1 16,16 v276 a16,16 0 0 1 '
            f'-16,16 h-576 a16,16 0 0 1 -16,-16 z" fill="{WHITE}" stroke="{RULE}" stroke-width="3"/>'
        )
        draw.mono(svg, 626, 152, "clinic_documents", size=21)
        for index, (file, is_new) in enumerate(files):
            y = 178 + index * 74
            card(svg, 610, y, 568, 62, fill="#FFF1DE" if is_new else draw.PAPER, radius=10)
            draw.icon_disc(svg, 646, y + 31, "document", draw.ORANGE if is_new else LINE, r=20)
            draw.text(svg, 682, y + 38, file, size=21, weight=700 if is_new else 400)
            if is_new:
                draw.text(svg, 1160, y + 38, "new", size=19, weight=700, fill=draw.RED, anchor="end")
        return ""

    chat_and_store(
        "file-store",
        "A folder for the files that your app writes",
        "Clinic assistant",
        [
            (True, ["Please write up today's visit."]),
            (False, ["Rex: sprained paw, a week's rest."]),
            (True, ["Yes, save it."]),
            (False, ["Saved."]),
        ],
        store,
        [
            ("lock", draw.TEAL, "Private", ["You need no cloud", "account of your own"]),
            ("gauge", draw.ORANGE, "A size limit", ["Smarter warns you", "at 80% full"]),
            ("funnel", draw.BLUE, "Separate tools", ["To find files, to save", "and to delete them"]),
            ("document", draw.YELLOW, "An end date", ["You choose when the", "files are deleted"]),
        ],
    )


# ---------------------------------------------------------------------------------------------------------------
# One picture each
# ---------------------------------------------------------------------------------------------------------------
def app_builder():
    """A conversation about an app, and the three things that come of it."""
    messages = [
        (True, ["Our clinic misses calls at night."]),
        (False, ["An assistant can answer them.", "Which ones need a person?"]),
        (True, ["Only the emergencies."]),
        (False, ["Then I recommend that it sends", "those to your vet on call."]),
    ]
    results = [
        ("document", draw.ORANGE, "A design that you can read", "What the app does, for whom, and why", "Design.md"),
        (
            "code",
            draw.BLUE,
            "The manifests, written for you",
            "Checked by Smarter as they are saved",
            "LLMClient  Guardrail",
        ),
        ("chat", draw.TEAL, "An assistant that works", "Created when you agree, and ready to try", "Apply"),
    ]
    claim = "Describe what you need, and design it together"
    svg = draw.Svg(
        1200,
        580,
        claim,
        f"{spoken(messages)} What comes of the conversation: "
        + "; ".join(f"{title}: {detail} ({name})" for _, _, title, detail, name in results)
        + ". App Builder asks, advises and writes. You decide.",
    )
    landing.heading(svg, claim)
    window(svg, 0, 70, 480, 420, "App Builder")
    chat(svg, 0, 148, 480, messages)
    arrow(svg, 502, 280, 578, 280)
    draw.track(svg, [(644, 140), (644, 420)], RULE, width=6)
    for index, (icon, color, title, detail, name) in enumerate(results):
        y = 140 + index * 140
        svg.add(f'<circle cx="644" cy="{y}" r="46" fill="{WHITE}"/>')
        draw.icon_disc(svg, 644, y, icon, color, r=38)
        draw.text(svg, 706, y - 16, title, size=25, weight=700)
        draw.text(svg, 706, y + 14, detail, size=20, fill=draw.INK2)
        draw.mono(svg, 706, y + 43, name, size=17)
    footer(svg, 520, "App Builder asks, advises and writes. You decide.")
    svg.save("app-builder")


def catalog():
    """A menu, a customer who tries a price of their own, and the order's total."""
    messages = [
        (True, ["A large margherita for $5?"]),
        (False, ["A large one is $15.50.", "Would you like a drink?"]),
        (True, ["Yes, and two colas."]),
    ]
    claim = "Every price comes from the Catalog"
    svg = draw.Svg(
        1200,
        580,
        claim,
        "The Catalog lists what a pizzeria sells: a margherita, medium for 12.00 or large for 15.50; mushrooms for 1.25; "
        f"olives, which are sold out; and a cola for 2.00. {spoken(messages)} The order: one large margherita, 15.50, and "
        "two colas, 4.00, a total of 19.50. The LLM talks with the customer. Smarter knows the prices and adds them up.",
    )
    landing.heading(svg, claim)
    for x, label in ((165, "What you sell"), (605, "What the customer says"), (1040, "What they pay")):
        draw.text(svg, x, 92, label, size=20, fill=draw.INK2, anchor="middle")
    card(svg, 2, 110, 328, 366, fill=WHITE, stroke=draw.ORANGE)
    draw.icon_disc(svg, 42, 152, "document", draw.ORANGE, r=22)
    draw.mono(svg, 76, 158, "pizza_menu", size=20)
    menu = [
        ("Margherita", "", True, False),
        ("Medium", "12.00", False, False),
        ("Large", "15.50", False, False),
        ("Toppings", "", True, False),
        ("Mushrooms", "1.25", False, False),
        ("Olives", "sold out", False, True),
        ("Drinks", "", True, False),
        ("Cola", "2.00", False, False),
    ]
    for index, (item, price, is_title, is_gone) in enumerate(menu):
        y = 208 + index * 34
        ink = LINE if is_gone else draw.NAVY
        draw.text(svg, 24 if is_title else 44, y, item, size=20, weight=700 if is_title else 400, fill=ink)
        draw.text(svg, 306, y, price, size=20, fill=ink, anchor="end")
    arrow(svg, 344, 293, 392, 293)
    window(svg, 404, 110, 402, 366, "Order your pizza")
    chat(svg, 404, 184, 402, messages)
    arrow(svg, 820, 293, 868, 293)
    card(svg, 882, 110, 316, 366, fill=WHITE, stroke=draw.TEAL)
    draw.icon_disc(svg, 922, 152, "cart", draw.TEAL, r=22)
    draw.text(svg, 956, 159, "Your order", size=22, weight=700)
    for y, item, price in ((226, "1  Large margherita", "15.50"), (268, "2  Cola", "4.00")):
        draw.text(svg, 906, y, item, size=20)
        draw.text(svg, 1174, y, price, size=20, anchor="end")
    svg.add(f'<rect x="906" y="298" width="268" height="2.5" fill="{RULE}"/>')
    draw.text(svg, 906, 346, "Total", size=25, weight=700)
    draw.text(svg, 1174, 346, "19.50", size=25, weight=700, anchor="end")
    draw.lines(svg, 906, 412, ["Added up by Smarter,", "to the cent"], size=19, leading=26)
    footer(svg, 510, "The LLM talks with the customer. Smarter knows the prices and adds them up.")
    svg.save("catalog")


def interview():
    """A question as a person sees it, the rule that chooses the next one, and who decides what."""
    modes = ["Survey", "Quiz", "Order", "Booking", "Application", "Triage", "Attestation", "Poll", "Checklist"]
    decides = ["Which question comes next", "Which answers are right", "What the score is"]
    helps = ["Grades an answer in", "the person's own words", "Fills in a step from", "the answers before it"]
    claim = "The same questions, by the same rules, for everyone"
    svg = draw.Svg(
        1200,
        590,
        claim,
        "A chat asks: How much programming have you done? The person rates it from 1 to 5. The Interview's rule: after 1 or 2 "
        "it ends, and after 3 to 5 it asks what they have built. Smarter decides: "
        + "; ".join(decides).lower()
        + f". The LLM {' '.join(helps[:2]).lower()}, and {' '.join(helps[2:]).lower()}. An Interview can be: {', '.join(modes).lower()}.",
    )
    landing.heading(svg, claim)
    window(svg, 0, 74, 450, 402, "Course finder")
    svg.add(f'<rect x="28" y="150" width="394" height="10" rx="5" fill="{draw.GREY_LINE}"/>')
    svg.add(f'<rect x="28" y="150" width="250" height="10" rx="5" fill="{draw.TEAL}"/>')
    draw.text(svg, 28, 190, "Question 3 of 5", size=18.5, fill=draw.INK2)
    draw.lines(
        svg, 28, 240, ["How much programming", "have you done?"], size=26, leading=34, fill=draw.NAVY, weight=700
    )
    for number in range(1, 6):
        x = 60 + (number - 1) * 82
        is_chosen = number == 4
        fill = draw.ORANGE if is_chosen else WHITE
        svg.add(
            f'<circle cx="{x}" cy="338" r="31" fill="{fill}" stroke="{draw.ORANGE if is_chosen else RULE}" '
            f'stroke-width="3"/>'
        )
        draw.text(
            svg, x, 346, str(number), size=23, weight=700, fill=WHITE if is_chosen else draw.NAVY, anchor="middle"
        )
    draw.text(svg, 28, 410, "None", size=18.5, fill=draw.INK2)
    draw.text(svg, 422, 410, "I do it for a living", size=18.5, fill=draw.INK2, anchor="end")

    # the rule that follows the answer
    arrow(svg, 470, 160, 526, 160)
    draw.track(svg, [(590, 160), (700, 112), (960, 112)], draw.ORANGE, width=8)
    draw.track(svg, [(590, 160), (700, 208), (1130, 208)], LINE, width=8)
    svg.add(f'<circle cx="582" cy="160" r="46" fill="{WHITE}"/>')
    draw.icon_disc(svg, 582, 160, "branch", draw.NAVY, r=38)
    for x, y, rule in ((800, 112, "3 to 5"), (800, 208, "1 or 2")):
        card(svg, x - 52, y - 21, 104, 42, fill=WHITE, stroke=RULE, radius=21)
        draw.text(svg, x, y + 7, rule, size=20, weight=700, anchor="middle")
    for x, y, width, label in ((900, 112, 300, "What have you built?"), (1010, 208, 190, "The end")):
        card(svg, x, y - 28, width, 56, fill=draw.PAPER, radius=28)
        draw.text(svg, x + width / 2, y + 7, label, size=21, weight=700, anchor="middle")

    svg.add(f'<rect x="490" y="268" width="370" height="208" rx="16" fill="{draw.NAVY}"/>')
    draw.text(svg, 516, 312, "Smarter decides", size=24, weight=700, fill=WHITE)
    for index, row in enumerate(decides):
        y = 356 + index * 40
        svg.add(f'<circle cx="524" cy="{y - 7}" r="5" fill="#FFC47A"/>')
        draw.text(svg, 542, y, row, size=20, fill=WHITE)
    card(svg, 876, 268, 324, 208, fill=draw.PAPER)
    draw.text(svg, 902, 312, "The LLM helps", size=24, weight=700)
    for first_row, y in ((0, 356), (2, 420)):
        svg.add(f'<circle cx="908" cy="{y - 7}" r="5" fill="{draw.ORANGE}"/>')
        draw.lines(svg, 926, y, helps[first_row : first_row + 2], size=20, leading=26, fill=draw.NAVY)

    label_widths = [30 + len(mode) * 10.4 for mode in modes]
    gap = (1200 - sum(label_widths)) / (len(modes) - 1)
    x = 0.0
    for mode, label_width in zip(modes, label_widths):
        card(svg, f"{x:.0f}", 512, f"{label_width:.0f}", 48, fill=draw.PAPER, radius=24)
        draw.text(svg, f"{x + label_width / 2:.0f}", 543, mode, size=19, weight=600, anchor="middle")
        x += label_width + gap
    svg.save("interview")


def guardrail():
    """The five places where a Guardrail reads what passes, around the LLM."""
    person_side = [
        ("Input", ["Hides personal data,", "stops a jailbreak"], 180, True),
        ("Output", ["Withholds what nobody", "should read"], 372, False),
    ]
    tool_side = [
        ("Definitions", "What a tool says about itself", 134, False),
        ("Arguments", "What the LLM sends out", 264, True),
        ("Tool results", "What somebody else wrote", 394, False),
    ]
    claim = "Five checkpoints around every LLM"
    svg = draw.Svg(
        1200,
        580,
        claim,
        "Between the person and the LLM: "
        + "; ".join(f"{title}: {' '.join(detail)}" for title, detail, _, _ in person_side)
        + ". Between the LLM and its tools: "
        + "; ".join(f"{title}: {detail}" for title, detail, _, _ in tool_side)
        + ". The rules are software, so they hold whatever the LLM is told.",
    )
    landing.heading(svg, claim)
    for x, width, icon, color, label in (
        (0, 190, "people", draw.BLUE, "A person"),
        (505, 190, "chip", draw.ORANGE, "The LLM"),
        (1010, 190, "globe", draw.YELLOW, "Its tools"),
    ):
        card(svg, x, 74, width, 404, fill=draw.PAPER)
        draw.icon_disc(svg, x + width / 2, 248, icon, color, r=46)
        draw.text(svg, x + width / 2, 336, label, size=25, weight=700, anchor="middle")

    def checkpoint(x, y, title, detail, is_rightward):
        """An arrow with a shield on it, and what is checked there."""
        ends = (x - 137, x + 137) if is_rightward else (x + 137, x - 137)
        arrow(svg, ends[0], y, ends[1], y)
        svg.add(f'<circle cx="{x}" cy="{y}" r="35" fill="{WHITE}"/>')
        draw.icon_disc(svg, x, y, "shield", draw.TEAL, r=28)
        draw.text(svg, x, y + 56, title, size=22, weight=700, anchor="middle")
        draw.lines(svg, x, y + 80, detail, size=18.5, leading=24, anchor="middle")

    for title, detail, y, is_rightward in person_side:
        checkpoint(347, y - 32, title, detail, is_rightward)
    for title, detail, y, is_rightward in tool_side:
        checkpoint(852, y - 18, title, [detail], is_rightward)
    footer(svg, 510, "The rules are software, so they hold whatever the LLM is told")
    svg.save("guardrail")


def node(svg, x, y, color, r=15):
    """One LLMClient of a strategy's graph, with a gap around it where the links end."""
    svg.add(f'<circle cx="{x}" cy="{y}" r="{r + 4}" fill="{draw.PAPER}"/>')
    svg.add(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}"/>')


def link(svg, start, end, color=LINE):
    """The line between two nodes.

    Draw it before them.
    """
    draw.track(svg, [start, end], color, width=5)


def sequence_graph(svg, middle, row):
    """Three LLMClients in a row."""
    link(svg, (middle - 110, row), (middle + 110, row))
    for step, color in enumerate(NODE_COLORS):
        node(svg, middle - 110 + step * 110, row, color, r=19)


def fan_graph(svg, middle, row, is_summary):
    """The request fans out to three LLMClients or, in a summary, their three answers come together in one."""
    hub_x, leaf_x, hub_color = middle - 80, middle + 80, draw.NAVY
    if is_summary:
        hub_x, leaf_x, hub_color = middle + 80, middle - 80, draw.YELLOW
    leaves = [row - 34, row, row + 34]
    for y in leaves:
        link(svg, (hub_x, row), (leaf_x, y))
    node(svg, hub_x, row, hub_color, r=19)
    for y, color in zip(leaves, NODE_COLORS):
        node(svg, leaf_x, y, color, r=12)


def supervisor_graph(svg, middle, row):
    """One LLMClient above the three that it hands work to."""
    for step, color in enumerate(NODE_COLORS):
        x = middle - 100 + step * 100
        link(svg, (middle, row - 26), (x, row + 30))
        node(svg, x, row + 30, color)
    node(svg, middle, row - 26, draw.NAVY, r=19)


def choice_graph(svg, middle, row, chosen):
    """Three LLMClients, of which one, the chosen, gets the request."""
    leaves = [row - 34, row, row + 34]
    colors = [RULE, RULE, RULE]
    colors[chosen] = draw.ORANGE
    for y, color in zip(leaves, colors):
        link(svg, (middle - 80, row), (middle + 90, y), color)
    for y, color in zip(leaves, colors):
        node(svg, middle + 90, y, color, r=12)
    node(svg, middle - 80, row, draw.NAVY, r=19)


def orchestrator():
    """The strategies that run, each as a small graph, and the summarizer that may follow any of them."""
    claim = "Five ways for LLMClients to work together"
    strategies = [
        ("sequential", "One after another", "Each works on the last one's answer"),
        ("parallel", "All at once", "Each answers the same request"),
        ("supervisor", "One leads the others", "It plans the work and hands it out"),
        ("router", "An LLM chooses", "It reads the request and picks one"),
        ("semantic_router", "Your examples choose", "The nearest in meaning wins"),
        ("summarizer", "And one sums up", "It may follow any of the five"),
    ]
    svg = draw.Svg(
        1200,
        626,
        claim,
        " ".join(f"{name}: {title}. {detail}." for name, title, detail in strategies)
        + " Every step of a run is recorded.",
    )
    landing.heading(svg, claim)

    graphs = {
        "sequential": lambda middle, row: sequence_graph(svg, middle, row),
        "parallel": lambda middle, row: fan_graph(svg, middle, row, is_summary=False),
        "supervisor": lambda middle, row: supervisor_graph(svg, middle, row),
        "router": lambda middle, row: choice_graph(svg, middle, row, chosen=1),
        "semantic_router": lambda middle, row: choice_graph(svg, middle, row, chosen=0),
        "summarizer": lambda middle, row: fan_graph(svg, middle, row, is_summary=True),
    }
    for index, (name, title, detail) in enumerate(strategies):
        x = (index % 3) * 408
        y = 70 + (index // 3) * 244
        card(svg, x, y, 384, 228, fill=draw.PAPER)
        middle = x + 192
        graphs[name](middle, y + 62)
        draw.text(svg, middle, y + 144, title, size=23, weight=700, anchor="middle")
        draw.text(svg, middle, y + 172, detail, size=18.5, fill=draw.INK2, anchor="middle")
        centered_mono(svg, middle, y + 203, name)
    footer(svg, 564, "One objective goes in, one result comes out, and every step between them is recorded")
    svg.save("orchestrator")


def prompt():
    """A conversation as it is saved, and what that makes possible."""
    messages = [
        ("people", draw.BLUE, "The person", "Do you teach Python?"),
        ("chip", draw.ORANGE, "The LLM calls a tool", "Search the course catalogue"),
        ("database", draw.TEAL, "The tool's result", "Two courses found"),
        ("chip", draw.ORANGE, "The LLM", "Yes, we have two courses."),
        ("document", draw.YELLOW, "Smarter's note", "What it did for this prompt"),
    ]
    uses = [
        ("chat", "Continue it", ["The next prompt reads what", "was said before"]),
        ("funnel", "Look into it", ["See each tool that was called,", "and what it returned"]),
        ("lock", "Let it go", ["Deleted after 90 days, or", "after the time you set"]),
    ]
    claim = "Every conversation, message by message"
    svg = draw.Svg(
        1200,
        580,
        claim,
        "A conversation's messages, saved in order: "
        + " ".join(f"{index}. {title}: {detail}." for index, (_, _, title, detail) in enumerate(messages, start=1))
        + " What you can do with it: "
        + "; ".join(f"{title}: {' '.join(detail)}" for _, title, detail in uses)
        + ".",
    )
    landing.heading(svg, claim)
    card(svg, 2, 72, 626, 420, fill=WHITE, stroke=draw.NAVY)
    draw.track(svg, [(96, 116), (96, 448)], RULE, width=5)
    for index, (icon, color, title, detail) in enumerate(messages):
        y = 118 + index * 82
        draw.text(svg, 36, y + 7, str(index + 1), size=21, weight=700, fill=draw.INK2, anchor="middle")
        svg.add(f'<circle cx="96" cy="{y}" r="33" fill="{WHITE}"/>')
        draw.icon_disc(svg, 96, y, icon, color, r=27)
        draw.text(svg, 144, y - 5, title, size=21, weight=700)
        draw.text(svg, 144, y + 21, detail, size=19.5, fill=draw.INK2)
    arrow(svg, 648, 282, 718, 282)
    for index, (icon, title, detail) in enumerate(uses):
        y = 72 + index * 143
        card(svg, 740, y, 460, 134, fill=draw.PAPER)
        draw.icon_disc(svg, 798, y + 67, icon, draw.NAVY, r=34)
        draw.text(svg, 854, y + 45, title, size=24, weight=700)
        draw.lines(svg, 854, y + 76, detail, size=19.5, leading=26)
    footer(svg, 520, "Each message is saved once, in its place in the conversation")
    svg.save("prompt")


def visitor():
    """Two visits, and what the assistant keeps between them."""
    first = [
        (True, ["I'm studying for the May exam."]),
        (False, ["Good. Shall we begin", "with chapter one?"]),
    ]
    second = [
        (True, ["Hello again."]),
        (False, ["Welcome back. How is your", "exam revision going?"]),
    ]
    facts = [
        ("chat", draw.BLUE, "Exam in May", "They said so"),
        ("growth", draw.TEAL, "Short answers", "Their likes show it"),
    ]
    rules = [
        ("shield", "Only with consent", "Your page asks them first"),
        ("lock", "Forget me", "Deletes it at once"),
        ("document", "90 days by default", "After the last visit, it goes"),
    ]
    claim = "An assistant that remembers people, with their consent"
    svg = draw.Svg(
        1200,
        520,
        claim,
        f"On the first visit. {spoken(first)} Smarter remembers: "
        + "; ".join(f"{title}, {source.lower()}" for _, _, title, source in facts)
        + f". A month later. {spoken(second)} "
        + " ".join(f"{title}: {detail}." for _, title, detail in rules),
    )
    landing.heading(svg, claim)
    window(svg, 0, 74, 400, 276, "First visit")
    chat(svg, 0, 156, 400, first)
    window(svg, 800, 74, 400, 276, "A month later")
    chat(svg, 800, 156, 400, second)
    arrow(svg, 414, 212, 466, 212)
    arrow(svg, 734, 212, 786, 212)
    card(svg, 480, 83, 240, 258, fill="#FFF1DE", radius=18)
    draw.text(svg, 600, 121, "What it keeps", size=21, weight=700, anchor="middle")
    for index, (icon, color, title, source) in enumerate(facts):
        y = 181 + index * 92
        draw.icon_disc(svg, 520, y, icon, color, r=23)
        draw.text(svg, 554, y - 3, title, size=19.5, weight=700)
        draw.text(svg, 554, y + 21, source, size=17, fill=draw.INK2)
    svg.add(f'<rect x="0" y="386" width="1200" height="112" rx="18" fill="{draw.NAVY}"/>')
    for index, (icon, title, detail) in enumerate(rules):
        x = 40 + index * 392
        draw.icon_disc(svg, x + 28, 442, icon, draw.ORANGE, r=28)
        draw.text(svg, x + 72, 436, title, size=22, weight=700, fill=WHITE)
        draw.text(svg, x + 72, 464, detail, size=18.5, fill=PALE_BLUE)
    svg.save("visitor")


if __name__ == "__main__":
    app_builder()
    catalog()
    interview()
    llmclient()
    api()
    connection()
    guardrail()
    mcpclient()
    mcpserver()
    orchestrator()
    prompt()
    provider()
    database()
    file_store()
    visitor()
