ADR-039: Catalogs and Complete Orders
=====================================

Status
------
Accepted

Context
-------
An Interview in ``mode: order`` takes an order today by asking multiple choice questions whose options have a
``price`` and a ``maxQuantity``. Smarter adds up the lines, asks the person to confirm the total, and calls
``submit.tool`` with the record. That is enough for a bake sale. The orders that businesses actually take need much
more, and a pizza shop shows why:

- **The menu is a tree, not a list.** A pizza has a size, which changes its price; a crust, of which the customer
  picks exactly one; toppings, of which they pick up to five, each with a price of its own; and ingredients that they
  may leave off. Sides and drinks have their own choices. Written as Interview steps, every pizza needs its own steps,
  and a menu of twenty pizzas becomes hundreds of options that no one can maintain.
- **People don't order in a fixed sequence.** "Two large pepperonis, one without olives, and a Coke" arrives in one
  sentence, and "actually, make the second one medium" arrives three messages later. A run of steps asks one question
  at a time and can't take that.
- **An LLM is a poor cashier.** Asked to keep a cart in the conversation, it invents items that aren't on the menu,
  forgets a modifier's price, and adds up totals wrongly, and nothing tells the customer.
- **The customer's details need checking against the world.** A delivery address must exist and lie inside the
  delivery area, which only a service such as Google Maps can say. Every operator has their own such services: an
  address validator, a loyalty program, a stock system, a payment link.

The menu also belongs to the business, not to one Interview. The same menu serves the delivery Interview, the pickup
Interview and an LLMClient that answers questions about allergens.

Decision
--------
1. **A Catalog is a SAM kind of its own.** It holds what can be ordered: ``currency``; ``categories``; ``items``, each
   with a stable ``id``, a name, a description, a price, its availability, its tags (``vegetarian``, ``spicy``) and the
   ingredients that a customer may remove; and ``modifierGroups``, such as Size, Crust or Toppings, each with
   ``min`` and ``max`` picks (exactly one, or up to five) and options that add to the price or replace it. An item
   names the groups that apply to it, so that one Toppings group serves every pizza. Prices are decimals, exact
   to the cent. A Catalog is owned, and shared, like every other resource (:doc:`ADR-036 <036-account-hierarchy>`).
2. **A Catalog is written in its manifest, and only there, for now.** Loading one from an operator's point of sale,
   a URL or a SQL plugin is a separate feature (`#1322 <https://github.com/smarter-sh/smarter/issues/1322>`__), which
   can fill the same model later without changing anything that reads it.
3. **Smarter owns the cart, and the LLM only asks for changes to it.** An Interview's ``order.catalog`` names a
   Catalog, and its ``cart`` step gives the LLM a small set of tools for the length of that step: look up items, add
   a line (item, quantity, modifier picks, removals and a note), change a line, remove a line, and view the cart.
   Smarter checks each call against the Catalog (the item exists and is available, every group's ``min`` and ``max``
   hold, the removal is allowed) and answers with the cart as it now stands, or with what to correct. Smarter computes
   every price and total, from the Catalog, in decimals. The chat shows the cart beside the conversation, and the step
   ends when the person checks out.
4. **The customer's details are typed field steps.** ``field`` steps gain the formats ``address`` (a structured
   address: lines, city, region, postal code, country) and ``datetime``, beside the existing ``email``, ``phone``,
   ``date``, ``number`` and ``url``. Smarter checks the format itself, as it does today.
5. **Integrations are tools that a step names, never code in Smarter.** A field step may name a ``validator.tool``,
   any of the LLMClient's tools (an Extension's, an MCP server's or an API plugin's), which Smarter calls with the
   value. Its JSON result says ``valid``, ``invalid`` with a reason, or ``suggestions`` to choose from, and may return
   a normalized value, such as the address that the geocoder found, which Smarter saves in place of what the person
   typed. An order may name a ``quote.tool``, which receives the cart and the details before the confirmation, and
   returns the fees and taxes. Smarter adds them to the order's total itself, and the person confirms that amount: an
   order is never placed without its quote. Google Maps address validation is a reference
   Extension, published like any other.
6. **``submit.tool`` receives the order, as it does today.** The run's record gains the cart's lines with their
   Catalog ids, modifiers, removals and prices, the details, and the quote. The existing rejected status, and the
   message that shows its reason, are unchanged.
7. **Simple orders keep working.** An order without ``catalog`` is taken from priced options, as it is now.

Alternatives Considered
-----------------------
- **Model the menu as Interview steps.** Rejected: the steps multiply with every item and modifier, the order is
  fixed, and the menu can't serve more than one Interview.
- **Let the LLM keep the cart in the conversation.** Rejected: it invents items and prices, and the business pays for
  every mistake. The LLM is good at understanding "the second one, medium", and Smarter is good at arithmetic, so each
  does its own part.
- **Build Google Maps, and other services, into Smarter.** Rejected: every operator needs different services, and a
  tool that a step names serves all of them, including ones that don't exist yet. Smarter already runs tools safely,
  with Secrets, sandboxing and the journal (:doc:`ADR-038 <038-tool-isolation-and-egress>`).
- **Load Catalogs from operators' systems first.** Deferred to #1322: every point of sale has its own format, and the
  manifest settles the model that those imports must fill.

Consequences
------------
**Positive:**

- A business can take a real order, with sizes, toppings, removals and a validated address, in a manifest, without
  writing code.
- Prices and totals are always the Catalog's, so the customer confirms a total that Smarter computed, not one that the
  LLM guessed.
- One Catalog serves many Interviews and LLMClients, and changing a price is one ``apply``.
- Validators and quotes are ordinary tools, so any operator can connect their own services, and Smarter's code doesn't
  grow with each one.

**Negative:**

- A new SAM kind is a large change: ``SAMKinds`` in smarter-types and its release, a journal migration, a broker,
  models, a web console list page, docs, example manifests, the api contract, and the SDKs.
- The cart step is a new way for an Interview to run: free conversation with tools inside a step, instead of one
  question at a time, which the engine, the harness and Smarter Chat all have to support.
- A validator or quote tool that is slow or down holds up the order. Smarter shows its failure and lets the person try
  again, but it can't take the order without it.
- Until #1322, a business whose menu changes daily must apply its Catalog's manifest daily.

Related ADRs
------------
- :doc:`ADR-005: Manifests <005-manifests>`
- :doc:`ADR-031: Pydantic Models Over Raw JSON <031-pydantic-over-json>`
- :doc:`ADR-036: Account Hierarchy and Resource Sharing <036-account-hierarchy>`
- :doc:`ADR-037: Orchestration Runtime <037-orchestration-runtime>`
- :doc:`ADR-038: Tool Isolation and Egress Control <038-tool-isolation-and-egress>`
