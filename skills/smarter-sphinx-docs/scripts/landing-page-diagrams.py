#!/usr/bin/env python3
"""
Draw the illustrations at the top of six pages of the docs' sidebar, docs/source/_static/landing/*.svg.

Usage: landing-page-diagrams.py [output folder]   (default: the folder above, from the repository root)

- student-path.svg, smarter-instructor.rst: how far a student can go, from a first class to a real contribution, and
  what the instructor gets. Its stages are those of the page's "From Educational Sandbox to Live Production".
- course-map.svg, smarter-instructors/example-courses/index.rst: every course design, by subject, and what each has.
- case-studies.svg, case-studies/index.rst: each case's problem, and the solution that it reaches.
- front-office.svg, smarter-frontoffice.rst: a chat that takes an order at midnight, and what else people do there.
- back-office.svg, smarter-backoffice.rst: the work between a person's question and its one short answer.
- core.svg, smarter-core.rst: the questions that the core answers once, for every resource.

The last three end with the same strip, which shows how the three groups of apps stand on one another.

The pages show them at about 60% of their size, near the top, so keep them wider than they are tall. Each is one
function, with its words in a list. Update course-map.svg when a course design is added, and case-studies.svg when a
case is. Run the script, and render the results to check them:
rsvg-convert -w 1500 docs/source/_static/landing/course-map.svg -o <scratchpad>/course-map.png.
"""

import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "../../.."))

# proxy-diagrams.py has the drawing functions, the icons and the colors. Its name has a hyphen, so an import statement can't load it.
_spec = importlib.util.spec_from_file_location("proxy_diagrams", os.path.join(HERE, "proxy-diagrams.py"))
assert _spec is not None and _spec.loader is not None
draw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(draw)
draw.OUT_DIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(REPO_ROOT, "docs/source/_static/landing")

WHITE = "#FFFFFF"
PALE_BLUE = "#C9D6EE"


def heading(svg, content):
    """The picture's claim, at its top."""
    draw.text(svg, svg.width / 2, 40, content, size=29, weight=700, anchor="middle")


def student_path():
    """How far a student can go with Smarter, and what the instructor gets."""
    stages = [
        ("laptop", draw.ORANGE, "Laptop sandbox", ["Build a working AI app", "in the first class"]),
        ("people", draw.YELLOW, "Class instance", ["Work with classmates,", "in a shared account"]),
        ("code", draw.TEAL, "Developer", ["Read, change and test", "the Python and React"]),
        ("globe", draw.BLUE, "Live production", ["Deploy on Kubernetes,", "for a real audience"]),
        ("branch", draw.NAVY, "Contributor", ["A reviewed pull request,", "for a portfolio"]),
    ]
    benefits = [
        ("24 course designs", "ready to teach"),
        ("A budget per student", "caps the cost of LLMs"),
        ("An account per class", "with a login for everyone"),
        ("Free and open source", "for you and your students"),
    ]
    svg = draw.Svg(
        1200,
        690,
        "From a first class to live production, on the same software",
        "A rising line with five stages of a student's work: "
        + "; ".join(f"{title}: {' '.join(body)}" for _, _, title, body in stages)
        + ". The manifests that students write in class run unchanged in production. For the instructor: "
        + "; ".join(f"{title}, {detail}" for title, detail in benefits)
        + ".",
    )
    heading(svg, "From a first class to live production, on the same software")
    left = 125
    spacing = 237
    bottom = 316
    rise = 47
    points = [(left + index * spacing, bottom - index * rise) for index in range(len(stages))]
    for index in range(len(stages) - 1):
        draw.track(svg, [points[index], points[index + 1]], stages[index][1], width=12)
    for (x, y), (icon, color, title, body) in zip(points, stages):
        svg.add(f'<circle cx="{x}" cy="{y}" r="46" fill="{WHITE}"/>')
        draw.icon_disc(svg, x, y, icon, color, r=39)
        draw.text(svg, x, y + 76, title, size=23, weight=700, anchor="middle")
        draw.lines(svg, x, y + 105, body, size=19, leading=25, anchor="middle")
    svg.add(f'<rect x="0" y="474" width="1200" height="50" rx="25" fill="{draw.PAPER}"/>')
    promise = "The manifests that students write in class run unchanged in production"
    draw.text(svg, 600, 506, promise, size=21, weight=600, anchor="middle")
    svg.add(f'<rect x="0" y="544" width="1200" height="146" rx="18" fill="{draw.NAVY}"/>')
    draw.text(svg, 600, 582, "For the instructor", size=19, fill=PALE_BLUE, anchor="middle")
    for index, (title, detail) in enumerate(benefits):
        x = 155 + index * 297
        draw.text(svg, x, 624, title, size=23, weight=700, fill=WHITE, anchor="middle")
        draw.text(svg, x, 654, detail, size=19, fill=PALE_BLUE, anchor="middle")
        if index > 0:
            svg.add(f'<rect x="{x - 149}" y="604" width="1.5" height="56" fill="#4A5B80"/>')
    svg.save("student-path")


def course_map():
    """Every course design, by subject, and what each one comes with."""
    subjects = [
        (
            "For everyone",
            "No programming needed",
            draw.ORANGE,
            ["Prompt engineering", "AI applications", "AI governance", "AI economics"],
        ),
        (
            "Software development",
            "Python and JavaScript",
            draw.BLUE,
            ["Back end", "Front end", "Full stack", "API design", "Extensions", "AI features"],
        ),
        (
            "Engineering practice",
            "How good teams work",
            draw.TEAL,
            ["Secure software", "Software quality", "Documentation", "Architecture", "Agentic coding", "Open source"],
        ),
        (
            "Platform operations",
            "Running it for real",
            draw.RED,
            ["Docker", "Kubernetes", "Infrastructure as code", "Self-hosted models"],
        ),
    ]
    master_classes = ["Django", "AI application development", "Python with agentic AI", "AI application security"]
    included = ["Schedules", "Graded assignments", "Rubrics", "Capstone projects", "Reading lists"]
    micro_count = sum(len(courses) for _, _, _, courses in subjects)
    svg = draw.Svg(
        1200,
        726,
        "24 free course designs, ready to teach",
        f"{micro_count} micro courses in four subjects. "
        + ". ".join(f"{title}: {', '.join(courses)}" for title, _, _, courses in subjects)
        + f". Four master classes of 18 hours: {', '.join(master_classes)}. Every design includes "
        + ", ".join(included).lower()
        + ".",
    )
    heading(svg, f"{micro_count + len(master_classes)} free course designs, ready to teach")
    width = 288
    top = 66
    height = 376
    for index, (title, detail, color, courses) in enumerate(subjects):
        x = index * (width + 16)
        svg.add(f'<rect x="{x}" y="{top}" width="{width}" height="{height}" rx="14" fill="{draw.PAPER}"/>')
        svg.add(
            f'<path d="M{x},{top + 84} v-70 a14,14 0 0 1 14,-14 h{width - 28} a14,14 0 0 1 14,14 v70 z" '
            f'fill="{color}"/>'
        )
        draw.text(svg, x + 22, top + 37, title, size=22.5, weight=700, fill=WHITE)
        draw.text(svg, x + 22, top + 65, detail, size=18, fill=WHITE)
        for row, course in enumerate(courses):
            y = top + 124 + row * 45
            svg.add(f'<circle cx="{x + 32}" cy="{y - 7}" r="6" fill="{color}"/>')
            draw.text(svg, x + 52, y, course, size=21, weight=600)

    svg.add(f'<rect x="0" y="458" width="1200" height="142" rx="14" fill="{draw.NAVY}"/>')
    draw.text(svg, 30, 498, "Master classes", size=24, weight=700, fill=WHITE)
    draw.text(svg, 222, 498, "18 hours each, for experienced developers", size=19, fill=PALE_BLUE)
    x = 30
    for name, label_width in zip(master_classes, (150, 330, 306, 306)):
        svg.add(f'<rect x="{x}" y="520" width="{label_width}" height="56" rx="10" fill="#34456C"/>')
        draw.text(svg, x + label_width / 2, 555, name, size=21, weight=600, fill=WHITE, anchor="middle")
        x += label_width + 16

    draw.text(svg, 600, 640, "Every design includes", size=19, fill=draw.INK2, anchor="middle")
    label_widths = [32 + len(name) * 11.2 for name in included]
    x = (1200 - sum(label_widths) - 14 * (len(included) - 1)) / 2
    for name, label_width in zip(included, label_widths):
        svg.add(
            f'<rect x="{x:.0f}" y="660" width="{label_width:.0f}" height="46" rx="23" fill="{WHITE}" '
            f'stroke="{draw.NAVY}" stroke-width="2.5"/>'
        )
        draw.text(svg, f"{x + label_width / 2:.0f}", 690, name, size=20, weight=600, anchor="middle")
        x += label_width + 14
    svg.save("course-map")


def case_studies():
    """Each case's problem, and the solution that it reaches."""
    cases = [
        (
            "Shadow AI",
            draw.ORANGE,
            ["Departments run AI projects", "that no one has counted"],
            ["Every project runs through", "Smarter, and none had to stop"],
        ),
        (
            "Ask Stanley",
            draw.TEAL,
            ["Prospective students ask", "questions at every hour"],
            ["An assistant answers from", "the live course catalogue"],
        ),
        (
            "Organizing for AI",
            draw.YELLOW,
            ["Only 2 of 40 employees can", "query the company's data"],
            ["Everyone asks it questions", "in plain language"],
        ),
        (
            "Confidential by Construction",
            draw.BLUE,
            ["Four departments share one", "database, salaries included"],
            ["Each assistant can read only", "its own department's tables"],
        ),
        (
            "The Board Pack",
            draw.RED,
            ["The board wants one report", "from four departments"],
            ["Their assistants write it together,", "and every step is authorized"],
        ),
        (
            "The Smarter Doodle",
            draw.NAVY,
            ["A sign-in page to decorate,", "and no artists to do it"],
            ["AI chooses the day and draws,", "and code checks its work"],
        ),
    ]
    svg = draw.Svg(
        1200,
        742,
        "Six problems, each followed to a working solution",
        "Each case study is a line from a problem to its solution. "
        + " ".join(f"{name}: {' '.join(problem)}. {' '.join(solution)}." for name, _, problem, solution in cases)
        + " Every claim can be checked, in public manifests and commits.",
    )
    heading(svg, "Six problems, each followed to a working solution")
    draw.text(svg, 316, 84, "The problem", size=19, fill=draw.INK2, anchor="end")
    draw.text(svg, 884, 84, "The solution", size=19, fill=draw.INK2)
    for index, (name, color, problem, solution) in enumerate(cases):
        y = 134 + index * 94
        draw.track(svg, [(350, y), (850, y)], color, width=10)
        draw.station(svg, 350, y, color)
        svg.add(f'<circle cx="850" cy="{y}" r="18" fill="{color}"/>')
        svg.add(
            f'<path d="M842,{y} l6,6 l11,-12" fill="none" stroke="{WHITE}" stroke-width="4" '
            f'stroke-linecap="round" stroke-linejoin="round"/>'
        )
        label_width = 370
        svg.add(
            f'<rect x="{600 - label_width / 2}" y="{y - 30}" width="{label_width}" height="60" rx="30" '
            f'fill="{WHITE}" stroke="{color}" stroke-width="5"/>'
        )
        draw.text(svg, 600, y + 8, name, size=23, weight=700, anchor="middle")
        draw.lines(svg, 316, y - 6, problem, size=20, leading=26, fill=draw.NAVY, anchor="end")
        draw.lines(svg, 884, y - 6, solution, size=20, leading=26, fill=draw.NAVY)
    svg.add(f'<rect x="0" y="676" width="1200" height="66" rx="16" fill="{draw.PAPER}"/>')
    evidence = "Every claim can be checked, in public manifests and commits"
    draw.text(svg, 600, 717, evidence, size=22, weight=700, anchor="middle")
    svg.save("case-studies")


def group_strip(svg, y, current):
    """The three groups of apps, each standing on the next, with the page's own highlighted."""
    groups = [
        ("Front Office", "where people meet it"),
        ("Back Office", "does the work"),
        ("Core", "decides what is allowed"),
    ]
    width = 376
    for index, (name, role) in enumerate(groups):
        x = index * (width + 36)
        is_current = name == current
        svg.add(
            f'<rect x="{x}" y="{y}" width="{width}" height="54" rx="27" '
            f'fill="{draw.ORANGE if is_current else draw.PAPER}"/>'
        )
        ink = WHITE if is_current else draw.NAVY
        svg.add(
            f'<text x="{x + width / 2}" y="{y + 34}" font-family="{draw.FONT}" font-size="20" fill="{ink}" '
            f'text-anchor="middle"><tspan font-weight="700">{name}</tspan><tspan dx="10">{role}</tspan></text>'
        )
        if index > 0:
            svg.add(
                f'<path d="M{x - 25},{y + 27} h13 m-6,-6 l6,6 l-6,6" fill="none" stroke="{draw.INK2}" '
                f'stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>'
            )


def bubble(svg, x, y, width, rows, fill, ink):
    """One message of a chat."""
    height = 24 + 27 * len(rows)
    svg.add(f'<rect x="{x}" y="{y}" width="{width}" height="{height}" rx="18" fill="{fill}"/>')
    draw.lines(svg, x + 20, y + 32, rows, size=20, leading=27, fill=ink)


def front_office():
    """A chat that takes an order at midnight, and what else people do in the front office."""
    activities = [
        (
            "chat",
            draw.ORANGE,
            "Ask a question",
            ["At any hour, on your website", "or at an address of its own"],
            "LLMClient",
        ),
        (
            "document",
            draw.TEAL,
            "Complete a task",
            ["A form, a quiz or a booking,", "one question at a time"],
            "Interview",
        ),
        ("cart", draw.BLUE, "Place an order", ["From what the business sells,", "with every price right"], "Catalog"),
        ("laptop", draw.RED, "Build an application", ["Describe what you need,", "in your own words"], "App Builder"),
    ]
    svg = draw.Svg(
        1200,
        672,
        "The front office: where people meet your AI",
        "A chat window at four minutes past midnight. A person asks whether the pizzeria still takes orders, and the "
        "assistant takes the order, with its price. Beside it, what people do in the front office: "
        + "; ".join(f"{title}: {' '.join(body)} ({app})" for _, _, title, body, app in activities)
        + ". The front office stands on the back office, and both stand on the core.",
    )
    heading(svg, "Where people meet your AI")
    # the chat window
    svg.add(
        f'<rect x="2" y="70" width="566" height="508" rx="20" fill="{WHITE}" stroke="{draw.NAVY}" stroke-width="4"/>'
    )
    svg.add(f'<path d="M2,132 v-42 a20,20 0 0 1 20,-20 h526 a20,20 0 0 1 20,20 v42 z" fill="{draw.NAVY}"/>')
    draw.text(svg, 28, 109, "orders.example.com", size=20, weight=600, fill=WHITE)
    draw.text(svg, 542, 109, "12:04 AM", size=20, fill=PALE_BLUE, anchor="end")
    bubble(svg, 258, 156, 286, ["Are you still taking orders?"], draw.BLUE, WHITE)
    bubble(svg, 26, 224, 240, ["Yes, until 2 AM.", "What would you like?"], draw.PAPER, draw.NAVY)
    bubble(svg, 298, 319, 246, ["Two large margheritas"], draw.BLUE, WHITE)
    bubble(svg, 26, 387, 348, ["Two large margheritas are $28.00.", "Shall I place the order?"], draw.PAPER, draw.NAVY)
    svg.add(f'<rect x="26" y="500" width="518" height="54" rx="27" fill="{WHITE}" stroke="#C9D1DF" stroke-width="2"/>')
    draw.text(svg, 50, 534, "Yes, please", size=20)
    svg.add(f'<circle cx="517" cy="527" r="20" fill="{draw.ORANGE}"/>')
    svg.add(
        f'<path d="M517,536 v-17 m-7,7 l7,-7 l7,7" fill="none" stroke="{WHITE}" stroke-width="3" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    # what people do
    for index, (icon, color, title, body, app) in enumerate(activities):
        y = 70 + index * 130
        draw.icon_disc(svg, 708, y + 56, icon, color, r=38)
        draw.text(svg, 772, y + 30, title, size=25, weight=700)
        draw.lines(svg, 772, y + 60, body, size=19.5, leading=25)
        draw.mono(svg, 772, y + 112, app, size=17)
    group_strip(svg, 610, "Front Office")
    svg.save("front-office")


def back_office():
    """The work between a person's question and its one short answer."""
    steps = [
        ("shield", draw.TEAL, "Screen it", ["Block abuse, and", "hide personal data"], ["Guardrail"]),
        ("chip", draw.ORANGE, "Ask a model", ["A provider's, or", "one that you run"], ["Provider", "LLMHost"]),
        (
            "database",
            draw.BLUE,
            "Look it up",
            ["In your databases,", "APIs and documents"],
            ["SqlPlugin", "Vectorsearch"],
        ),
        ("shield", draw.TEAL, "Check the reply", ["Before anybody", "reads it"], ["Guardrail"]),
        ("document", draw.YELLOW, "Record it", ["The whole exchange,", "for later"], ["Prompt"]),
    ]
    svg = draw.Svg(
        1200,
        690,
        "The back office: the work behind one short answer",
        "A person asks when their order will arrive, and reads: tomorrow, by noon. Between the two, the back office "
        "works in five steps. "
        + " ".join(f"{title}: {' '.join(body)} ({', '.join(kinds)})." for _, _, title, body, kinds in steps)
        + " Each part is set up once, and used by every application. The back office stands on the core, and the front "
        "office stands on it.",
    )
    heading(svg, "The work behind one short answer")
    draw.text(svg, 600, 118, "What the person sees", size=20, fill=draw.INK2, anchor="middle")
    svg.add('<path d="M470,136 h260" stroke="#C9D1DF" stroke-width="3" stroke-dasharray="3 9" stroke-linecap="round"/>')
    bubble(svg, 36, 88, 286, ["When will my order arrive?"], draw.BLUE, WHITE)
    bubble(svg, 946, 88, 218, ["Tomorrow, by noon."], draw.PAPER, draw.NAVY)
    # the back office, below the line of what the person sees
    svg.add(f'<rect x="0" y="180" width="1200" height="410" rx="18" fill="{draw.NAVY}"/>')
    draw.text(svg, 600, 222, "What the back office does", size=20, fill=PALE_BLUE, anchor="middle")
    left = 120
    spacing = 240
    y = 290
    right = left + spacing * (len(steps) - 1)
    line = "#8FA3CC"
    draw.track(svg, [(left, 142), (left, y), (right, y), (right, 154)], line, width=8)
    svg.add(f'<path d="M{right - 15},160 L{right},140 L{right + 15},160 z" fill="{line}"/>')
    for index, (icon, color, title, body, kinds) in enumerate(steps):
        x = left + index * spacing
        svg.add(f'<circle cx="{x}" cy="{y}" r="47" fill="{draw.NAVY}"/>')
        draw.icon_disc(svg, x, y, icon, color, r=40)
        draw.text(svg, x, y + 82, title, size=24, weight=700, fill=WHITE, anchor="middle")
        draw.lines(svg, x, y + 112, body, size=19.5, leading=26, fill=PALE_BLUE, anchor="middle")
        for row, kind in enumerate(kinds):
            half_width = len(kind) * 17 * 0.602 / 2
            draw.mono(svg, f"{x - half_width:.0f}", y + 178 + row * 25, kind, size=17, fill="#FFC47A")
    reuse = "Set up each part once, and use it in every application"
    draw.text(svg, 600, 562, reuse, size=22, weight=700, fill=WHITE, anchor="middle")
    group_strip(svg, 626, "Back Office")
    svg.save("back-office")


def core():
    """The questions that the core answers once, for every resource."""
    resources = [("chat", "LLMClient"), ("shield", "Guardrail"), ("merge", "Proxy"), ("plus", "Any new kind")]
    questions = [
        ("people", draw.BLUE, ["Who is", "asking?"], ["A person or a", "program"], ["User", "SmarterAuthToken"]),
        (
            "tree",
            draw.TEAL,
            ["What may", "they do?"],
            ["Their role, and", "who owns it"],
            ["Account"],
        ),
        ("gauge", draw.ORANGE, ["What may", "it spend?"], ["Over the limit,", "it is refused"], ["Budget"]),
        ("lock", draw.RED, ["Which", "credential?"], ["Stored encrypted,", "and used by name"], ["Secret"]),
        ("document", draw.YELLOW, ["What record", "is left?"], ["An entry for", "every operation"], ["Journal"]),
    ]
    svg = draw.Svg(
        1200,
        648,
        "The core: five questions, answered once for everything",
        "An LLMClient, a Guardrail, a Proxy and any new kind of resource all stand on one foundation, the core, which "
        "answers five questions for each of them. "
        + " ".join(
            f"{' '.join(question)} {' '.join(answer)} ({', '.join(names)})."
            for _, _, question, answer, names in questions
        )
        + " The front office and the back office stand on the core.",
    )
    heading(svg, "Five questions, answered once for everything")
    width = 276
    for index, (icon, name) in enumerate(resources):
        x = 24 + index * (width + 16)
        is_next = icon == "plus"
        dashes = ' stroke-dasharray="9 7"' if is_next else ""
        svg.add(
            f'<rect x="{x}" y="72" width="{width}" height="76" rx="14" fill="{WHITE}" stroke="{draw.NAVY}" '
            f'stroke-width="3"{dashes}/>'
        )
        svg.add(f'<rect x="{x + width / 2 - 7}" y="150" width="14" height="28" fill="{draw.NAVY}"/>')
        draw.icon_disc(svg, x + 40, 110, icon, draw.INK2 if is_next else draw.NAVY, r=22)
        draw.text(svg, x + 74, 118, name, size=23, weight=700)
    svg.add(f'<rect x="0" y="176" width="1200" height="388" rx="18" fill="{draw.NAVY}"/>')
    card_width = 218
    for index, (icon, color, question, answer, names) in enumerate(questions):
        x = 24 + index * (card_width + 15.5)
        middle = x + card_width / 2
        svg.add(f'<rect x="{x}" y="200" width="{card_width}" height="340" rx="14" fill="{WHITE}"/>')
        draw.icon_disc(svg, middle, 256, icon, color, r=36)
        draw.lines(svg, middle, 334, question, size=25, leading=30, fill=draw.NAVY, weight=700, anchor="middle")
        draw.lines(svg, middle, 406, answer, size=20, leading=26, anchor="middle")
        for row, name in enumerate(names):
            half_width = len(name) * 17 * 0.602 / 2
            draw.mono(svg, f"{middle - half_width:.0f}", 488 + row * 27, name, size=17)
    group_strip(svg, 594, "Core")
    svg.save("core")


if __name__ == "__main__":
    student_path()
    course_map()
    case_studies()
    front_office()
    back_office()
    core()
