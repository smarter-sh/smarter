Smarter Catalog
===============

Overview
--------

A **Smarter Catalog** is what a business sells, written down once where Smarter can check it: its items, the choices
that each item offers, and their prices. A pizzeria lists its pizzas, their sizes and toppings, and its drinks; a
bookshop its titles; a training department the workshops it runs. An order :doc:`Interview <smarter-interview>` takes
its items from a Catalog, as :doc:`ADR-039 </adr/039-catalogs-and-orders>` describes.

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
Interview takes orders from it. Its manifest is the only
source of its contents for now: a Catalog that loads itself from a point-of-sale or e-commerce system is a planned
feature (`issue #1322 <https://github.com/smarter-sh/smarter/issues/1322>`__). Until then, an export from such a
system can be turned into a manifest and applied whenever the menu changes.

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
- ``items``, at least one. Each has a ``price``, may name its ``category`` and the ``modifierGroups`` it offers, lists
  the ingredients that a customer may ask to leave off in ``removable``, and limits the quantity of one order line
  with ``maxQuantity`` (20 by default, at most 99).

Every item, option, group and category has an ``id``: lowercase letters, digits, underscores and hyphens, unique in its
list. Orders and their records refer to these ids, so keep an id when you rename the thing it names. ``available:
false`` takes an item or an option off the menu without deleting it.

Prices are decimals of up to 4 places, and never negative. Write them in quotes, as above, to keep their trailing
zeros: YAML reads an unquoted ``12.00`` as a number, and Smarter keeps it as ``12.0``, the same amount written
differently.

Smarter refuses a Catalog whose ids repeat, whose item names a category or group that doesn't exist, whose group asks
for more picks than it has options, or whose item has two groups that both set its price. The error names the item
or group, and what to correct.

Technical Reference
-------------------

.. toctree::
   :maxdepth: 1

   catalog/manifest
   catalog/models
   catalog/cart
   catalog/views
