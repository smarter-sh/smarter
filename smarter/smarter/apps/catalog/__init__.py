"""
The Catalog app: what a business sells, for an LLMClient's orders.

A Catalog is a SAM kind (ADR-039). Its manifest holds the business's categories, its items with their prices, the
modifier groups that change an item, such as a size or toppings, and the ingredients that a customer may leave off.
An order Interview names a Catalog, and Smarter checks each line of the order, and computes its price, from it.
"""
