Smarter Catalog
===============

Overview
--------

A **Smarter Catalog** is what a business sells, written down once where Smarter can check it: its items, the choices
that each item offers, and their prices. A pizzeria lists its pizzas, their sizes and toppings, and its drinks; a
bookshop its titles; a training department the workshops it runs. An order :doc:`Interview <smarter-interview>` takes
its items from a Catalog, as :doc:`ADR-039 </adr/039-catalogs-and-orders>` describes.

.. image:: /_static/resources/catalog.svg
   :alt: The Catalog lists what a pizzeria sells: a margherita, medium for 12.00 or large for 15.50; mushrooms for
         1.25; olives, which are sold out; and a cola for 2.00. The person: A large margherita for $5? The assistant:
         A large one is $15.50. Would you like a drink? The person: Yes, and two colas. The order: one large
         margherita, 15.50, and two colas, 4.00, a total of 19.50. The LLM talks with the customer. Smarter knows the
         prices and adds them up.
   :width: 100%
   :class: img-bottom-margin

A menu pasted into a system prompt works until somebody orders. The LLM then reads the prices from text, adds them up
in its head, and may agree to a topping that the shop doesn't have, or to a price that a persuasive customer suggests.
A Catalog moves those facts out of the prompt and into data. Smarter validates the Catalog when it is applied, so a
missing size or a duplicated item is caught before any customer sees it, and every price is an exact decimal, so that
three items at 0.10 cost 0.30, never 0.30000000000000004. That puts every decision that involves money where
Smarter can make it from the Catalog, and leaves the LLM to do what it does well: talk with the customer.

How It Works
------------

A Catalog is a Smarter resource, defined by a YAML manifest, and managed with the ``smarter`` CLI:

.. code-block:: console

   smarter apply -f pizza-menu.yaml
   smarter get catalogs
   smarter describe catalog pizza_menu
   smarter delete catalog pizza_menu

Like every resource, a Catalog has an owner, and it may be shared with the owner's account. An order Interview names
it in ``order.catalog``, and its chat's LLM then fills each person's cart from it, with tools whose every price
Smarter computes from the Catalog (see the Interview's ``order`` mode). Smarter keeps a Catalog for as long as an
Interview takes orders from it. The manifest lists the Catalog's contents, or names the system that they
come from, such as a point-of-sale system or a database, and Smarter then keeps them current (see `Loading the Catalog
From Your Systems`_).

The Manifest
------------

This Catalog is a small pizzeria's menu, with prices in Canadian dollars:

.. code-block:: yaml

   apiVersion: smarter.sh/v1
   kind: Catalog
   metadata:
     name: pizza_menu
     description: A pizzeria's menu.
     version: 1.0.0
   spec:
     currency: CAD
     categories:
       - id: pizzas
         name: Pizzas
       - id: drinks
         name: Drinks
     modifierGroups:
       - id: size
         name: Size
         pricing: replace
         min: 1
         max: 1
         options:
           - id: medium
             name: Medium
             price: "12.00"
           - id: large
             name: Large
             price: "15.50"
       - id: toppings
         name: Extra toppings
         max: 2
         options:
           - id: mushrooms
             name: Mushrooms
             price: "1.25"
           - id: olives
             name: Olives
             price: "1.00"
             available: false
     items:
       - id: margherita
         name: Margherita
         category: pizzas
         description: Tomato, mozzarella and basil.
         price: "12.00"
         tags: [vegetarian]
         modifierGroups: [size, toppings]
         removable: [basil]
       - id: cola
         name: Cola
         category: drinks
         price: "2.00"
         maxQuantity: 6

``spec`` holds four things:

- ``currency``, a three-letter ISO 4217 code, ``USD`` by default. A Catalog has one currency.
- ``categories``, the menu's sections, which an item names with ``category``.
- ``modifierGroups``, the choices that items offer. A group gives the number of options a customer picks, from
  ``min`` (0 by default, so the group is optional) to ``max`` (1 by default). Each option's ``price`` is added to the
  item's price, unless the group's ``pricing`` is ``replace``: then the option's price is the item's price, as a size
  usually is. A ``replace`` group takes exactly one pick, and an item has at most one.
- ``items``, at least one, unless the Catalog has a ``source`` (below). Each has a ``price``, may name its ``category`` and the ``modifierGroups`` it offers, lists
  the ingredients that a customer may ask to leave off in ``removable``, and limits the quantity of one order line
  with ``maxQuantity`` (20 by default, at most 99).

Every item, option, group and category has an ``id``: lowercase letters, digits, underscores and hyphens, unique in its
list. Orders and their records refer to these ids, so keep an id when you rename the thing it names. ``available:
false`` takes an item or an option off the menu without deleting it. It says what the business offers today, never how
many it has in stock: stock belongs to an inventory system, which the next section comes back to.

Prices are decimals of up to 4 places, and never negative. Write them in quotes, as above, to keep their trailing
zeros: YAML reads an unquoted ``12.00`` as a number, and Smarter keeps it as ``12.0``, the same amount written
differently.

Smarter refuses a Catalog whose ids repeat, whose item names a category or group that doesn't exist, whose group asks
for more picks than it has options, or whose item has two groups that both set its price. The error names the item
or group, and what to correct.

Loading the Catalog From Your Systems
-------------------------------------

A menu typed into a manifest is a copy, and a copy drifts. Prices change, specials come and go, and the menu that a
business actually sells from already lives somewhere else: a point-of-sale system, an ecommerce platform, a database.
So a Catalog can name that place as its ``source``, instead of listing its contents, and Smarter reads the categories,
modifier groups and items from it, then reads them again every ``refreshMinutes``:

.. code-block:: yaml

    apiVersion: smarter.sh/v1
    kind: Catalog
    metadata:
      name: pizzeria_menu
      description: The menu, read from the point-of-sale system every half hour.
      version: 1.0.0
    spec:
      source:
        url: https://pos.example.com/menu.json
        refreshMinutes: 30

A source is one of three things:

- ``url``, an https address that returns the contents as JSON or YAML. Smarter fetches it as it fetches everything
  outside the platform: from public addresses only.
- ``plugin``, the name of one of your :doc:`Plugins <smarter-llmtool>`, called with the source's ``arguments``. A
  SqlPlugin whose query selects the menu from your own database is a source; so is an ApiPlugin that reads it from a
  point-of-sale system's api. A query that returns one row with one column, e.g. ``SELECT menu_json FROM menus WHERE
  shop = 1``, returns that column's value as the contents.
- ``mcpClient`` and ``tool``, a tool of one of your :doc:`MCPClients <smarter-mcpclient>`, called with the
  source's ``arguments``, for a system that offers an MCP server.

Whichever it is, the source returns the contents in the manifest's own schema, ``currency``, ``categories``,
``modifierGroups`` and ``items``, and Smarter checks them exactly as it checks a manifest. The Catalog is read as soon
as you apply its manifest, and then every ``refreshMinutes``, from 5 minutes to a week, 60 by default.

A source can fail: a server is down, a query breaks, someone publishes a menu with an item that names a missing size.
Then only the Catalog's status changes. Orders keep the last menu that loaded, and ``smarter describe`` shows why
the load failed, alongside when the last good one happened and when the next is due:

.. code-block:: yaml

    status:
      load:
        loadedAt: "2026-12-22T15:00:12Z"
        error: "The source returned contents that aren't valid: items.margherita: there is no modifier group size."
        nextLoadAt: "2026-12-22T16:00:12Z"
        items: 24

A price that changes between a customer's choice and their checkout is never charged silently. The cart prices every
line again from the current Catalog before checkout, takes the new price, and tells the customer what changed, or
which item is no longer offered.

Stock lives in a system of its own. For an operator who runs Microsoft Dynamics, SAP or another inventory system, what is
sold and what is on the shelf are separate systems, kept by different people, and stock changes by the minute and by
location. So the cart asks one question, whether an item can be ordered now, in one place
(``smarter.apps.frontoffice.catalog.cart.availability``), which today reads the Catalog's ``available`` flags, and
which an inventory will answer when Smarter connects to one.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   catalog/manifest
   catalog/models
   catalog/cart
   catalog/sources
   catalog/views
