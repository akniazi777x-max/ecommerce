# E-Commerce Order Processing System

A console-based order processing system written in core Python. It uses functions, standard-library modules only, and no classes, external libraries, databases, APIs, or frameworks.

The program validates orders, calculates discounts and shipping, manages inventory and pending stock reservations, handles payment confirmation, prevents duplicate orders, optionally persists processed order IDs in JSON, and generates a sales report.

## Requirements

- Python 3.7 or newer.
- No third-party packages are required.

## How to Run

Run the main program:

```bash
python ecommerce.py
```

Run the complete test suite:

```bash
python test_ecommerce.py
```

Expected test result for the current version:

```text
133/133 tests passed
```

Check Python syntax and compilation:

```bash
python -m py_compile ecommerce.py test_ecommerce.py
```

## Business Rules

**Validation**

Orders are rejected safely if they contain an invalid order ID, invalid customer name, no items, unknown product IDs, invalid quantities, insufficient available stock, or an invalid payment status. A malformed order does not stop the remaining batch.

**Catalog**

Product prices must be finite and non-negative. Stock must be a non-negative whole number. Invalid values, including booleans, NaN, infinity, and negative values, are rejected.

**Discounts**

Discounts are calculated on the order subtotal:

| Subtotal | Discount |
|---|---:|
| $1,000 or more | 15% |
| $500 or more | 10% |
| $200 or more | 5% |
| Below $200 | 0% |

**Shipping**

Shipping is free when the subtotal is $500 or more. Otherwise, the shipping fee is $20.

**Payment**

Only successfully paid orders contribute to revenue, discounts, and shipping collected. Pending and rejected orders do not contribute to these totals.

**Inventory and Pending Reservations**

- Paid orders reduce inventory only after successful processing.
- Accepted pending orders reserve their required quantities.
- Reservations prevent other orders from using the same unavailable stock.
- Pending reservations do not immediately deduct physical inventory.
- `confirm_payment()` converts a valid reservation into a paid order and deducts stock exactly once.
- `cancel_pending_order()` releases a pending reservation without deducting inventory.
- `expire_pending_order()` releases a pending reservation in the same way as cancellation.
- A reservation can only be used once.

Pass the same reservations dictionary to calls that need to share pending-order reservations.

**Duplicate Order Protection**

Successfully paid order IDs are remembered to prevent duplicate processing. Pending and rejected orders are not marked as successfully processed. A pending order can later be paid using its matching order ID and reservation.

Pass the same processed IDs set to later calls when duplicate protection needs to be shared across calls.

**Optional JSON Persistence**

Persistent duplicate protection is available through the optional `storage_path` argument in `process_order()`, `process_all_orders()`, and `confirm_payment()`.

- Successfully paid order IDs are saved in a JSON file.
- Later calls can load previously saved IDs to prevent duplicate payments.
- Pending and rejected order IDs are not saved.
- A missing JSON file is treated as an empty store.
- Corrupt, unreadable, or invalid stored data raises `ValueError` rather than silently discarding duplicate protection.
- Writes use a temporary file and atomic replacement.
- If saving fails during payment processing, the operation is rolled back so inventory and reservation state remain consistent.

JSON persistence is optional. Without `storage_path`, no JSON file is read or written.

**Money Calculations**

Money calculations use integer cents and `Decimal` with `ROUND_HALF_UP` rounding to avoid floating-point calculation drift.

**Revenue**

Revenue is the merchandise amount of successfully paid orders after discounts, excluding shipping:

`Revenue = Subtotal - Discount`

Shipping is reported separately as total shipping collected.

**Reports**

The sales report includes total, paid, pending, and rejected orders; revenue; discounts; shipping; top customer; top-selling products (including ties); and low-stock products.

**Options**

`process_all_orders()` supports `include_shipping` and `apply_discount` options. Only these option names are accepted, and their values must be real booleans.

**Type Hints**

The project includes Python type hints throughout its functions, including the nested helper function. Type aliases describe the dictionary-based data structures. Type hints document expected types for readers and tools; they do not enforce types at runtime.

## Testing

The test suite contains 133 tests covering:

- Order validation and malformed input.
- Discounts, shipping, and money rounding.
- Inventory updates and overselling prevention.
- Pending stock reservations and payment confirmation.
- Reservation cancellation and expiry.
- Duplicate order protection.
- JSON persistence, corrupted files, and write failures.
- Reporting, edge cases, and type annotations.

All 133 tests pass in the current tested version.