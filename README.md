# E-Commerce Order Processing System

A small console program written in core Python (no classes, no external libraries, no database).
It validates orders, calculates discounts and shipping, updates stock for paid orders,
and prints a sales report.

## Required Python version

Python 3.7 or newer (developed and tested with Python 3.12).

## How to run

```
python ecommerce.py
```

## How to run the tests

```
python test_ecommerce.py
```

Each test prints `PASS` or `FAIL`, followed by a summary line such as `65/65 tests passed`.

## Business rules

**Validation** - an order is rejected (and never changes stock) if it has: an empty or invalid order ID,
an empty or invalid customer name, no items, an unknown product ID, a quantity that is not a positive whole
number, more quantity than is in stock (the same product on several lines is added together), or a payment
status other than `paid` / `pending`. A malformed order never stops the rest of the batch.

**Catalog** - a product needs a finite price of zero or more and a whole-number stock of zero or more
(booleans, NaN, infinity, negative numbers and other types are rejected).

**Maximum order amount** - an order whose subtotal (price x quantity, before discount) is above $1,000,000,000,000
is rejected like any other invalid order: stock is not changed and the remaining orders are still processed.

**Discount** (on the subtotal)

| Subtotal | Discount |
|---|---|
| $1000 or more | 15% |
| $500 or more | 10% |
| $200 or more | 5% |
| below $200 | 0% |

**Shipping** - free when the subtotal is $500 or more, otherwise $20.

**Payment** - only `paid` orders count as completed. `pending` and rejected orders add nothing to revenue,
discount or shipping totals and never change stock.

**Inventory** - stock is reduced only when a paid order is processed successfully.

**Duplicate orders** - an order ID that was already processed successfully (paid) is rejected before any
stock is deducted. A pending order is not "processed", so the same ID may later be paid, once.
To keep this protection across several `process_all_orders` calls, pass the same set of IDs each time.

**Options** - `process_all_orders(..., include_shipping=True/False, apply_discount=True/False)`.
Only these two names are accepted and the values must be real booleans; anything else raises `ValueError`.

**Money** - calculated in whole cents with Decimal rounding (halves round up), so there is no floating-point error.

**Revenue** - the merchandise amount of paid orders after discounts, **excluding shipping** (subtotal minus discount).
Shipping charges are never part of revenue; they are reported separately as "Total Shipping".
(Sample: revenue $1,490.00 + shipping $20.00 = $1,510.00 paid by customers.)

**Report** - total, paid, pending and rejected orders; revenue (excluding shipping), discount and shipping totals;
top customer (by total amount paid, shipping included); top-selling product (by units in paid orders, ties are all listed); products with stock of 10 or less.

## Expected sample console output

```
Order processing results:
  ORD001 (Ali): PAID | subtotal $1,250.00, discount $187.50, shipping $0.00, total $1,062.50
  ORD002 (Ahmed): PAID | subtotal $450.00, discount $22.50, shipping $20.00, total $447.50
  ORD003 (Ali): PENDING

Inventory after processing:
  P001: Laptop    stock 9
  P002: Mouse     stock 48
  P003: Keyboard  stock 18
  P004: Monitor   stock 14

========== SALES REPORT ==========

Total Orders: 3
Paid Orders: 2
Pending Orders: 1
Rejected Orders: 0

Total Revenue: $1,490.00
Total Discount: $210.00
Total Shipping: $20.00

Top Customer: Ali
Top Selling Product: Mouse, Keyboard (tie, 2 units each)

Low Stock Products:
- Laptop (P001): 9 left

==================================
```
