Smarter Interview
=================

Overview
--------

A **Smarter Interview** is a structured conversation that an :doc:`LLMClient <smarter-llmclient>` holds with each
person in its chat, before the chat is handed over to the LLM: a survey, a quiz, an order, a booking, an application,
a triage, an attestation, a poll or a checklist.

.. image:: /_static/resources/interview.svg
   :alt: A chat asks: How much programming have you done? The person rates it from 1 to 5. The Interview's rule:
         after 1 or 2 it ends, and after 3 to 5 it asks what they have built. Smarter decides: which question comes
         next; which answers are right; what the score is. The LLM grades an answer in the person's own words, and
         fills in a step from the answers before it. An Interview can be: survey, quiz, order, booking, application,
         triage, attestation, poll, checklist.
   :width: 100%
   :class: img-bottom-margin

A university can check the Python skills that a course requires, a
training team can quiz employees at the end of a module, an admissions office can ask each applicant the same
questions in the same order, and a pizzeria can take an order whose total is never a matter of the LLM's opinion.

An LLM can be told to run a quiz in its system prompt, and it will do a creditable job, but it decides for itself which
question comes next, whether an answer is right, and what the score is, and it decides a little differently each time.
That's fine for a conversation and fatal for an assessment, whose results mean something only when every person meets
the same rules. So an Interview takes those decisions away from the LLM. Its manifest declares the steps, the rules
that choose the next one, the right answers and the points, and Smarter follows them, step by step, and keeps the
score. The LLM is called only for the two jobs that need it: grading an answer that the person wrote in their own
words, against the manifest's rubric, and filling in a step whose content can't be known in advance, such as two
courses that match the person's earlier answers (see `Steps That the LLM Fills In`_).

How It Works
------------

An Interview is a Smarter resource, defined by a YAML manifest, and managed with the ``smarter`` CLI:

.. code-block:: console

   smarter apply -f course-finder.yaml
   smarter get interviews
   smarter describe interview course_finder
   smarter delete interview course_finder

The web console lists your Interviews under **Interviews**, in the sidebar's Harnesses, with each one's mode and
number of steps. From the list you can clone, rename and delete an Interview, open its manifest, and read its reports.
Smarter keeps an Interview for as long as an LLMClient holds it.

An LLMClient holds an Interview by naming it in its manifest's ``spec.config.interview``. The name resolves to the
user's own Interview first, and otherwise to one shared with them.

.. code-block:: yaml

   spec:
     config:
       interview: course_finder

The Interview starts with the first message of each chat session. From then on, Smarter answers every message itself:
it saves the answer to the step that waits, chooses the step that follows, and replies with it. Smarter Chat shows
each step as a question with buttons, a rating, or a box for a written answer, with a progress bar under the chat's
header. A client that doesn't show questions, such as a script that calls the chat's API, gets each step as text
with numbered options, answered in words.

Once the Interview is over, the chat is the LLMClient's ordinary chat. The LLM reads the steps, the answers and the
result in the conversation, so it can pick up where the Interview left off, for example to recommend a course. In a
survey, a message that answers nothing, such as a question about one of the options, goes to the LLM right away, and
the step still waits for its answer. A quiz asks for the answer again.

The Manifest
------------

This survey helps a prospective student at Stackademy, the example university of Smarter's courses, choose a first
course:

.. code-block:: yaml

   apiVersion: smarter.sh/v1
   kind: Interview
   metadata:
     name: course_finder
     description: Asks what a prospective student wants to learn.
     version: 1.0.0
   spec:
     mode: survey
     steps:
       - name: welcome
         type: content
         prompt: A few questions will help us to suggest a course.
       - name: style
         type: pair
         prompt: Which one appeals to you more?
         options: [A live classroom, A course at my own pace]
       - name: topics
         type: multipleChoice
         prompt: What would you like to learn?
         options: [Python, Databases, Prompt engineering]
         maxPicks: 2
         allowOther: true
       - name: experience
         type: rating
         prompt: How much programming have you done?
         next:
           - when: [1, 2]
             goTo: end
       - name: projects
         type: text
         prompt: What have you built?

``spec.mode`` says what the Interview is for, ``survey`` or ``quiz`` here, or one of the modes in `Orders, Bookings
and Other Modes`_, and ``spec.start`` names the first step, which is the first one of the list
by default. Each step has a ``name``, a ``type`` and a ``prompt``, which is its question, or the text that a ``content``
step shows. Prompts and options are Markdown, so a step can show an image or a link.

Steps
~~~~~

Each type of step asks for a different kind of answer:

- ``content`` shows text, images or video, and asks nothing. The person continues when they've read it.
- ``pair`` shows two ``options`` side by side, and the person prefers one, both or neither. Each option may be up to
  2,000 characters, enough for a paragraph or an image with a caption.
- ``multipleChoice`` lists 2 to 10 ``options``, of up to 200 characters each. ``maxPicks`` lets the person pick more
  than one, and ``allowOther: true`` lets them write an answer of their own.
- ``rating`` asks for a number from 1 to ``scale``, which is 5 by default and at most 10.
- ``text`` asks for an answer in the person's own words.
- ``field`` asks for one value, which Smarter checks against its ``format``: ``text`` (the default), ``email``,
  ``phone``, ``date`` (year-month-day), ``number``, ``url``, ``address`` or ``datetime``. A number may have a
  ``minValue`` and a ``maxValue``, and any field a ``pattern``, a regular expression that the whole answer must match.
  ``required: false`` lets the person say ``skip``. A value that doesn't fit is asked for again, with what to fix.

Two formats give the record a value that a program can use without reading the person's words again. People write
addresses in as many ways as there are countries, so the LLMClient's model sorts an ``address`` into its parts: two
lines of street address, a city, a region, a postal code, and the country's two-letter ISO code. Smarter asks for a
missing street, city or country before the Interview goes on, and charges the sorting's tokens as it charges a quiz's
grading. A ``datetime`` is written as ``2026-12-24 18:30`` and read in the step's ``timezone``, an IANA name such as
``America/Toronto`` (``UTC`` by default), because 18:30 names a different moment in every time zone. ``future:
true`` refuses a time that has passed, as a delivery must:

.. code-block:: yaml

   - name: address
     type: field
     format: address
     prompt: Where should we deliver the flowers?
   - name: when
     type: field
     format: datetime
     timezone: America/Toronto
     future: true
     prompt: When should they arrive?

The record keeps the person's words in the answer's ``other`` and the typed value beside them in its ``value``: the
address's parts, or the moment as ISO 8601 with its offset from UTC, such as ``2026-12-24T18:30:00-05:00``. The
runs page and the CSV show the value.

A format proves that an answer is well formed, but only a service that knows the world can say that it is true: a
well-formed address may not exist, or may lie outside the shop's delivery area. So a field's ``validator.tool`` names
one of the LLMClient's tools, an Extension's, an MCP server's or an API plugin's, and Smarter calls it with the step's
name, its question, the person's words and the typed value, once the answer has passed the format's own checks. The
tool answers with a JSON object whose ``status`` says what it found:

.. code-block:: yaml

   - name: address
     type: field
     format: address
     validator:
       tool: check_address
     prompt: Where should we deliver the flowers?

.. code-block:: text

   {"status": "valid", "value": {"line1": "100 Main Street", "city": "Toronto", "region": "ON",
                                 "postal_code": "M5V 1A1", "country": "CA"}}
   {"status": "invalid", "reason": "We don't deliver outside Toronto."}
   {"status": "suggestions", "suggestions": [{"line1": "100 Main Street", "city": "Toronto", "country": "CA"},
                                             {"line1": "100 Main Avenue", "city": "Toronto", "country": "CA"}]}

A ``valid`` result may give a ``value``, such as the address as the geocoder found it, which the record keeps in place
of the one that the LLM sorted. An ``invalid`` one is refused, and the person reads its ``reason`` before the step is
asked again. Suggestions, up to nine, are listed with numbers, and the person picks one by replying with its number,
or sends a new answer. An address field's values and suggestions are addresses, and any other field's are text. The
call takes the path of every tool call, through the Guardrails and into the thread, where the workbench shows it.
Because an order must not go out with an address that nobody checked, a tool that is missing, blocked or answers
anything else lets nothing through: Smarter tells the person that it couldn't check the answer, and asks again.

Four more types belong to one mode each: ``cart`` to an order, ``outcome`` to a triage, ``attest`` to an attestation
and ``check`` to a checklist, described with their modes below.

The Order of the Steps
~~~~~~~~~~~~~~~~~~~~~~

Each step's ``next`` is a list of rules. After the person answers, Smarter takes the first rule whose ``when`` matches
the answer, and goes to the step that its ``goTo`` names, or finishes the Interview at ``goTo: end``. A rule without
``when`` matches every answer. When no rule matches, the next step in the list follows, and the Interview finishes
after the last one. In the survey above, a person who rates their programming 1 or 2 finishes early, because the last
question is about what they've built.

``when`` names one answer, or a list of answers, any of which matches: an option's text, a pair's ``both`` or
``neither``, a rating's number, a check's ``pass``, ``fail`` or ``na``, or, for a scored step, ``correct`` or
``incorrect``. Every step must be reachable from
the first one, and no path may lead back to a step that it has passed, so every Interview finishes. ``smarter apply``
refuses a manifest that breaks either rule, or a rule that names an answer that its step can't have.

Quizzes
-------

A quiz scores its answers. A ``multipleChoice`` step is scored when it lists its ``correct`` options, and a ``text``
step when it has a ``rubric``, against which the LLM grades the answer. ``points`` says what a step is worth, 1 by
default. A ``when: incorrect`` rule can send a person who got a question wrong to an easier one, so that the quiz
adapts to them.

.. code-block:: yaml

   spec:
     mode: quiz
     quiz:
       passingScore: 70      # percent of the points
       showAnswers: atEnd    # or afterEach, or never
       maxAttempts: 3        # without it, any number
       requireSignIn: true   # or false, the default
       timeLimitMinutes: 20  # without it, no limit
     steps:
       - name: lists
         type: multipleChoice
         prompt: What does len([1, 2, 3]) return?
         options: ["2", "3", "4"]
         correct: ["3"]
         next:
           - when: correct
             goTo: explain_loop
           - goTo: lists_easier
       - name: lists_easier
         type: multipleChoice
         prompt: Which of these is a list?
         options: ["[1, 2]", "(1, 2)", "{1, 2}"]
         correct: ["[1, 2]"]
       - name: explain_loop
         type: text
         prompt: In your own words, what does a for loop do?
         rubric: Says that it repeats code once for each item.
         points: 2

At the end, the person sees their score, whether they passed, and, unless ``showAnswers`` is ``never``, the right
answers.

``maxAttempts`` counts the attempts of each signed-in person. An anonymous person can start the quiz again in a new chat
session, because Smarter can't tell who they are. For a quiz that counts toward a grade, set ``requireSignIn: true``: the
quiz then asks an anonymous person to sign in instead of starting, so the limit holds for everyone who takes it. The
LLMClient must accept signed-in users: set the ``mode`` of its ``authentication`` to ``optional`` or ``required``, as
:doc:`Smarter LLMClient <smarter-llmclient>` describes. A chat in the workbench is an anonymous session, so to try the
questions there, apply the quiz without ``requireSignIn`` first.

When ``timeLimitMinutes`` runs out, the next message ends the quiz: the step that waited scores
nothing, and the score counts only the steps that the person was asked. The tokens of the LLM's grading are charged to the chat's prompt, as an ordinary reply's are.

Orders, Bookings and Other Modes
--------------------------------

A survey and a quiz end with their answers. Most structured conversations end with something done: a pizza is ordered,
a session is booked, a ticket is opened. Each of the other modes is a pattern of steps that does one of those jobs,
with the rules that make it safe to hand to a chat, and each ends with a **record**: the answers, by step, and what the
mode adds, such as an order's lines and total. Smarter saves the record with the run, and sends it to
``submit.tool``, the name of one of the LLMClient's tools, as its users know it: a plugin's name, or an MCP server's
or an extension's tool.

.. code-block:: yaml

   spec:
     mode: order
     order:
       currency: EUR          # the ISO 4217 code of the prices. Defaults to USD
     submit:
       tool: place_order      # called with the record, once the person confirms
     steps:
       - name: pizzas
         type: multipleChoice
         prompt: Which pizzas would you like?
         options:
           - text: Margherita
             price: 12.5
             maxQuantity: 5   # how many of it the person may order. Defaults to 1
           - text: Pepperoni
             price: 14
             maxQuantity: 5
       - name: address
         type: field
         prompt: Where should we deliver it?

Smarter calls the tool as though the LLM had, so the call takes the path of every tool call: the LLMClient's
Guardrails screen the record first, the call is charged and journaled, and the call and its result join the
conversation, where the workbench shows them and the LLM reads them. A result that is a JSON object with ``"status":
"rejected"`` refuses the record, for its ``reason``. Any other result accepts it, and a ``message`` in the result is
shown to the person, which is how an order's reply carries its final price or a booking its reference. A run that
runs out of time sends nothing, and an Interview without ``submit`` only saves its record.

``order``
   Priced options turn a multiple choice into a menu. The person picks an item once for each one they want, up to its
   ``maxQuantity``, and no item is required. At the end, Smarter shows the lines and the total, the sum of each price
   times its quantity, and asks the person to confirm. **Change** goes back to the first step, and the new answers
   replace the old ones. Only **Confirm** sends the record. Payment is the receiving tool's job, so the chat asks
   only for what the steps declare, and card details stay out of the conversation.

   A real menu outgrows buttons as soon as a pizza comes in two sizes with a choice of toppings. Such an order takes
   its items from a :doc:`Catalog <smarter-catalog>`, named in ``order.catalog``, in one ``cart`` step:

   .. code-block:: yaml

      spec:
        mode: order
        order:
          catalog: pizza_menu    # the Catalog's currency is the order's
        submit:
          tool: place_order
        steps:
          - name: cart
            type: cart
            prompt: What would you like to order?
            instructions: Suggest a drink with every pizza.   # optional
          - name: address
            type: field
            format: address
            prompt: Where should we deliver it?

   At the cart step, the person orders in their own words, "two large margheritas, one without basil", and the LLM
   fills the cart with tools that Smarter answers itself: it looks items up, adds, changes and removes lines, and
   shows the cart. Smarter checks every line against the Catalog and prices it, so the LLM can neither invent a
   topping nor agree to a discount, and a choice that the person hasn't made yet, such as a size, comes back to the
   LLM as a question to ask. Each reply carries the cart as it stands, its lines and subtotal, in the Interview's
   progress. Smarter Chat shows it there as one line, such as "Your cart: 3 items, $37.50", with the amount written
   as the person's language writes it, and the line opens to show each item with its options and price. The person checks out with the step's **Check out** button, or by telling the LLM that they have
   everything. Smarter prices the cart again at checkout: if a price
   changed or an item sold out since it was added, the person is told and asked again, rather than charged a price
   they never saw. ``instructions`` adds to what the LLM is told while it takes the order. The cart's tools cost
   nothing but the LLM's tokens, and their calls are charged to the Catalog.

   Each line of the record names the item, its id in the Catalog, the options picked in each group, the ingredients
   left off, the person's note, the unit price and the line's total. Every amount in an order's record is an exact
   decimal, written as a string, such as ``"35.50"``, which the receiving tool reads without rounding.

   The price on a Catalog is rarely the price that a business customer pays. Their contract discount, the freight to
   their dock and the sales tax of their region are worked out by the company's ERP or CRM, such as SAP S/4HANA,
   Microsoft Dynamics 365 or Salesforce, whose pricing rules the finance team already maintains. An order hands that
   arithmetic to those systems by naming a ``quote.tool``: one of the LLMClient's tools, usually an
   :doc:`Extension <smarter-llmtool>` that calls the system's pricing api. Once the person has answered the last step,
   Smarter calls the tool with the order's record, and the person confirms the price that the tool returns.

   Take a distributor of industrial supplies whose customers reorder through a chat, priced and booked in SAP:

   .. code-block:: yaml

      spec:
        mode: order
        order:
          catalog: supplies              # item ids match the ERP's material numbers
        quote:
          tool: price_order              # asks the ERP to price the order, before the person confirms it
        submit:
          tool: create_sales_order       # creates the sales order in the ERP, once the person confirms
        steps:
          - name: cart
            type: cart
            prompt: What would you like to order?
          - name: account
            type: field
            prompt: What is your customer account number?
            validator:
              tool: check_account        # finds the account in the CRM, or refuses the number
          - name: ship_to
            type: field
            format: address
            prompt: Where should we ship it?

   The tool receives the order's record as its arguments, the same record that ``submit.tool`` receives later, without
   the charges. Each line carries the item's id in the Catalog, and each answer its typed value, so the Extension
   passes the ERP the customer, the materials, the quantities and the ship-to address with no parsing:

   .. code-block:: text

      {"interview": "supplies_reorder", "mode": "order", "run": 4127, ...,
       "answers": [{"step": "account", "other": "100482", ...},
                   {"step": "ship_to", "value": {"line1": "40 Industrial Rd", "city": "Toronto", "region": "ON",
                                                  "postal_code": "M9W 1A1", "country": "CA", ...}, ...}],
       "order": {"currency": "CAD", "catalog": "supplies", "total": "1828.00",
                 "lines": [{"item": "Nitrile gloves, case", "item_id": "MAT-20417", "quantity": 40, "price": "38.50",
                            "total": "1540.00", ...},
                           {"item": "Shop towels, box", "item_id": "MAT-31102", "quantity": 12, "price": "24.00",
                            "total": "288.00", ...}],
                 "charges": [], "grand_total": null}}

   The Extension asks the ERP to price the order without booking it, then returns what the ERP added, each charge a
   label and an amount, negative for a discount. Each of the common platforms has an api for this:

   SAP S/4HANA
      The `Sales Order Simulation api <https://api.sap.com/api/API_SALES_ORDER_SIMULATION_SRV/overview>`__
      (``API_SALES_ORDER_SIMULATION_SRV``) runs the full sales order logic and saves nothing. The Extension posts an
      ``A_SalesOrderSimulation`` whose sold-to party is the account, whose ship-to party is the address and whose items
      are the lines' material numbers and quantities. The simulation answers with the order's pricing elements, the
      condition records of the customer's pricing procedure, such as a contract discount, freight and output tax,
      along with the customer's credit check. Each pricing element that the Catalog's price doesn't already include
      becomes a charge, labeled with its condition type's description.

   Microsoft Dynamics 365 Sales
      The Extension creates a draft quote for the account, with a quote product for each line, then calls the
      `RecalculatePrice action <https://learn.microsoft.com/dynamics365/sales/developer/reference/recalculateprice-action>`__
      with ``entityLogicalName`` set to ``quote``, which applies the account's price list and discounts. It reads the
      quote's discount, freight and tax columns back as charges. The quote stays in draft, and the submit tool turns
      it into the sales order.

   Salesforce CPQ
      The `Calculate Quote api <https://developer.salesforce.com/docs/revenue/cpq-developer-guide/guide/cpq-quote-api-calculate-final.html>`__
      prices a quote model without saving it: a ``PATCH`` to ``/services/apexrest/SBQQ/ServiceRouter`` with the
      loader ``SBQQ.QuoteAPI.QuoteCalculator``. The Extension builds the quote model from the account and the lines'
      product codes, and turns the calculated quote's discounts and additional charges into charges. Price rules and
      discount schedules that the sales operations team maintains in CPQ apply to the chat's orders as they do to the
      sales reps' quotes.

   When the ERP refuses, because the account is on credit hold or an item can't ship to that region, the tool says
   why:

   .. code-block:: text

      {"status": "quoted",
       "charges": [{"label": "Contract discount (10%)", "amount": "-182.80"},
                   {"label": "Freight", "amount": "95.00"},
                   {"label": "HST (13%)", "amount": "226.23"}],
       "message": "Ships from the Mississauga warehouse on Tuesday."}

      {"status": "rejected", "reason": "Account 100482 is on credit hold. Please call accounts receivable."}

   The person then reads the order, each charge, the amount due and the tool's message:

   .. code-block:: text

      Your order:

      - 40 × Nitrile gloves, case: 1540.00 CAD
      - 12 × Shop towels, box: 288.00 CAD

      Total: 1828.00 CAD
      Contract discount (10%): -182.80 CAD
      Freight: 95.00 CAD
      HST (13%): 226.23 CAD
      Amount due: 1966.43 CAD

      Ships from the Mississauga warehouse on Tuesday.

      Would you like to place it?

   Smarter adds the charges to the order's total itself, as exact decimals, and ignores any total in the tool's
   result, so the amount that the person confirms is always the sum of the lines they can see. A rejected order shows
   the tool's reason, and the person changes the order or tries again. An order is never placed without its quote:
   when the tool is missing, blocked or fails, the confirmation says that the fees and taxes couldn't be added yet,
   and Confirm calls the tool again rather than placing the order. Changing the order forgets its quote, and the
   changed order is priced afresh. The record that ``submit.tool`` receives carries the charges and the amount due,
   as ``charges`` and ``grand_total``, so the sales order that it creates matches, line for line, the price that the
   customer accepted.

   A typed account number proves nothing about who typed it. The validator only confirms that the account exists, so
   in production the quote and submit tools also check that the person may order for it: against the record's
   ``user``, the hash that stands for a signed-in person, once the company has linked it to the account, or against a
   second fact that only the customer knows, such as a recent invoice number, asked in a step of its own.

``booking``
   A booking's times usually come from a ``multipleChoice`` with ``generate``, whose instructions tell the LLM to look
   up the free times with the LLMClient's tools. The person confirms the time, and ``submit.tool`` books it. A time
   stays free for others while the person decides, so it can be taken in the meantime: when the tool refuses the
   booking, Smarter says why and shows the step again, which the LLM fills in with fresh times.

``application``
   An application is a form: ``field`` steps, each checked as it is answered, then ``submit.tool`` with the values.

``triage``
   A triage's rules lead each answer to an ``outcome`` step, whose ``prompt`` tells the person what happens next, and
   whose ``route`` names where the record goes, for example ``billing``. Reaching an outcome ends the run.

``attestation``
   An ``attest`` step is a statement, which a signed-in person agrees to by typing their full name. The record keeps the
   statement as it was shown, the name, the Interview's version and the time, and is never changed. Signing takes a
   signed-in person, because the record must say who agreed, so an anonymous chat session is asked to sign in.

``poll``
   A poll takes one vote from each signed-in person, and one from each anonymous chat session. ``poll.showResults``
   shows the totals after each vote (``afterVote``, the default), once at the end (``atEnd``), or ``never``, and
   ``poll.anonymous: true`` leaves the voter out of the record.

``checklist``
   A ``check`` step passes, fails or doesn't apply, and a failure needs a note that says what is wrong. Smarter Chat
   shows the three results as buttons, of which the person picks one, above a box for the note. Its rules may
   name ``pass``, ``fail`` or ``na``, so that a failure can lead to a follow-up check. At the end, Smarter lists the
   failures, and ``submit.tool`` receives them with the record.

``submit`` belongs to an order, a booking, an application, a triage or a checklist, and ``quote`` to an order. ``smarter apply`` refuses a
section or a step type in a mode that doesn't use it, a priced option outside an order, an order with neither priced
options nor a Catalog, a Catalog without exactly one ``cart`` step, and a triage, an attestation or a checklist
without the step type that it needs. Smarter keeps a Catalog for as long as an Interview takes orders from it.

Steps That the LLM Fills In
---------------------------

Some steps depend on what only the LLMClient's tools know. A course finder should offer courses that exist this term
and suit what the person has said so far, and those live in a database, where the manifest can't reach them. A ``pair``, a ``multipleChoice`` or a
``content`` step may therefore have ``generate``, whose ``instructions`` tell the LLM how to fill the step in when the
person reaches it:

.. code-block:: yaml

   - name: pick_course
     type: pair
     prompt: Which of these suits you better?
     generate:
       instructions: >
         Look up two introductory courses with stackademy_sql that cover the topics that the
         person chose, and offer them as the two options, with each course's cost and description.
     next:
       - when: neither
         goTo: more_topics

The LLM fills in what the type of step needs: a pair's two options, a multiple choice's options, or a content step's
text, which replaces its ``prompt``. It works with the LLMClient's model and tools, its plugins, MCP servers,
extensions and Vectorsearches, and it reads the conversation so far, so the step can depend on the person's earlier
answers. Here the LLM calls the Stackademy plugin with the topics that the person picked, reads the courses that it
returns, and writes them as the two options. The manifest keeps the structure: the step's place in the Interview, its
question and its rules are still the manifest's own.

The LLM may call tools for as many rounds as the platform allows an ordinary prompt, and must then fill the step in.
What it writes is checked as a manifest's own options are: a pair has exactly two, a multiple choice two to ten, all
different from one another and within the same lengths. The LLMClient's :doc:`Guardrails <smarter-guardrail>` screen
it too, the arguments of each tool call before it runs and the filled-in step before the person sees it, so a
Guardrail that redacts personal data or blocks off-topic content applies to a generated step as it does to any
reply.

**When the LLM fails.** The LLM can fail to fill a step in: the provider is down, the tool returns nothing useful, or
what it writes doesn't fit the step. Then the step shows its own ``options``, or a content step its own ``prompt``,
so that declaring them gives every generated step a fallback:

.. code-block:: yaml

   - name: topics
     type: multipleChoice
     prompt: What would you like to learn next?
     options: [Python, Databases]
     generate:
       instructions: Offer the topics of the courses that follow the course that the person chose.

Smarter skips a ``pair`` or ``multipleChoice`` step that declares no options, and the Interview goes on as though
the person had picked nothing: a rule without ``when`` applies, or else the next step of the list.

Three rules follow from options that aren't known until the step is shown:

- **A generated step has neither a score nor prices.** It may not have ``correct``, a ``rubric`` or ``points``, because the LLM would
  be choosing its own right answers, and an order's priced options are the manifest's own. Use ``generate`` in surveys, and in a quiz's unscored steps.
- **Its rules can't name its options.** A rule's ``when`` may name a pair's ``both`` or ``neither``, and a rule
  without ``when`` applies to every answer, but an option's text can't be checked when the manifest is applied.
- **Its options don't change.** Smarter saves the options that a step showed with the person's answer, and reads the
  answer against them. A step that is asked again shows the same options, and the Interview's results record what
  each person was actually offered.

The tokens of every request that fills a step in are charged to the chat's prompt, as the grading of a quiz's answers
is.

Following a Run in the Workbench
--------------------------------

In sandbox mode, the :doc:`Prompt Engineer's Workbench </smarter-framework/smarter-chat>` shows a note for every step
of a run, in a style of its own: when the Interview started, which step Smarter asked, the answer that it saved and
what it was worth, how the LLM graded a written answer, which rule chose the next step, and how the Interview ended.
A generated step adds a note that says which tools the LLM called and how many tokens it used, or why it failed and
whether the step showed its own options or was skipped. The notes are for the prompt engineer alone: Smarter keeps them out
of the LLM's requests, and out of the chat that the person taking the Interview sees.

Reports
-------

An Interview's runs are what it exists to collect, so each Interview has a **Reports** tab in the web console's list.
The report adds up the runs of a range of days: how many started, finished and timed out, and how many records the
submit tool accepted or refused. Below that come each step's answers, with how many people picked each option and how
many wrote an answer of their own, and what the mode adds: a quiz's average score and its passes and failures, an
order's items and total, a triage's outcomes, and a checklist's failed checks. The runs follow, newest first, each
with its answers, and the **CSV** button downloads them all, one row per run and one column per step, ready for a
spreadsheet.

The answers come from each run's record, which Smarter saves when the run ends, so a run in progress counts in the
totals but adds no answers yet.

A run took place in the chat of one LLMClient, and its answers belong to the person who gave them, which decides who
reads them. The Interview's owner reads the runs of every LLMClient that holds it, because the questions are theirs.
Someone who holds a shared Interview in an LLMClient of their own reads only that LLMClient's runs, and a superuser
reads them all. Answers can hold personal data, such as the email address that a field asked for, so Smarter never
writes one to its logs, and the CSV marks any answer that a spreadsheet would run as a formula as plain text.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   interview/cart
   interview/engine
   interview/generation
   interview/manifest
   interview/models
   interview/modes
   interview/notes
   interview/reports
   interview/steps
   interview/tasks
