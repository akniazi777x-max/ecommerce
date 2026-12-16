"""
E-Commerce Order Processing System (console only, core Python, no classes).

How the program is organised
    1. Starter data         - functions that return FRESH copies of the data
    2. Validation           - products, items, orders (return error lists)
    3. Calculations         - subtotal, discount, shipping
    4. Order processing     - business logic, the only place stock changes
    5. Reporting            - build the numbers, then format/print them
    6. main()               - runs the starter data

LEGB scope rules (Local, Enclosing, Global, Built-in) used on purpose:
    - Built-in  : len(), sum(), round(), sorted(), max() ...
    - Global    : only READ-ONLY constants below (no mutable global state)
    - Enclosing : process_all_orders() -> the nested handle_order() reads and
                  updates `processed_ids` / `results` that belong to its parent
    - Local     : every other variable lives inside its own function

Revenue definition: revenue = merchandise amount of PAID orders after discounts,
EXCLUDING shipping (subtotal - discount). Shipping is never part of revenue; it
is reported separately as "shipping collected". Only paid orders count towards
revenue, discount and shipping: pending and rejected orders add nothing.

Money: all calculations use whole cents (integers) with Decimal rounding
(ROUND_HALF_UP), so there is no floating-point drift. Amounts are converted
back to dollars only when they are stored in results.

Duplicate protection: only successfully processed PAID orders are remembered
in a set of order IDs. Pass the same set to later process_all_orders() calls
to keep protecting against duplicates across calls.
"""

from decimal import Decimal, ROUND_HALF_UP

# ---------------------------------------------------------------------------
# Read-only constants (Global scope). Nothing below is ever modified.
# ---------------------------------------------------------------------------
# Discount rules: (minimum subtotal in dollars, discount rate), highest first
DISCOUNT_TIERS = ((1000, 0.15), (500, 0.10), (200, 0.05))
# Shipping rules: free at or above FREE_SHIPPING_MIN, otherwise SHIPPING_FEE
FREE_SHIPPING_MIN = 500
SHIPPING_FEE = 20
# Products with stock at or below this number are reported as low stock
LOW_STOCK_THRESHOLD = 10
CENTS_PER_DOLLAR = 100
# Largest order subtotal (in dollars) that will be accepted. Bigger orders are
# rejected so no amount can overflow a float. At this limit the value is 1e14
# cents, below 2**53, so cents still convert to dollars exactly.
MAX_ORDER_AMOUNT = 1_000_000_000_000
VALID_PAYMENT_STATUSES = {"paid", "pending"}
DEFAULT_OPTIONS = {"include_shipping": True, "apply_discount": True}


# ---------------------------------------------------------------------------
# 1. Starter data (functions return new objects so the original is never changed)
# ---------------------------------------------------------------------------
def get_starter_products():
    return {
        "P001": {"name": "Laptop", "price": 1200, "category": "Electronics", "stock": 10},
        "P002": {"name": "Mouse", "price": 25, "category": "Accessories", "stock": 50},
        "P003": {"name": "Keyboard", "price": 75, "category": "Accessories", "stock": 20},
        "P004": {"name": "Monitor", "price": 300, "category": "Electronics", "stock": 15},
    }


def build_order(order_id, customer, items, payment_status):
    """Build an order dictionary. items is a list of (product_id, quantity)."""
    return {
        "order_id": order_id,
        "customer": customer,
        "items": [{"product_id": pid, "quantity": qty} for pid, qty in items],
        "payment_status": payment_status,
    }


def get_starter_orders():
    return [
        build_order("ORD001", "Ali", [("P001", 1), ("P002", 2)], "paid"),
        build_order("ORD002", "Ahmed", [("P003", 2), ("P004", 1)], "paid"),
        build_order("ORD003", "Ali", [("P002", 5)], "pending"),
    ]


# ---------------------------------------------------------------------------
# 2. Validation
# ---------------------------------------------------------------------------
def non_empty_text(value):
    return isinstance(value, str) and value.strip() != ""


def is_positive_int(value):
    # bool is a subclass of int in Python, so it must be excluded explicitly
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def is_valid_price(value):
    # 0 <= value < infinity is False for NaN, negatives and infinity (zero is allowed)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf")


def is_valid_stock(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate_product(product_id, product):
    """Return a list of problems with one product (empty list = valid)."""
    if not non_empty_text(product_id):
        return ["product ID must be non-empty text"]
    if not isinstance(product, dict):
        return ["product data must be a dictionary"]
    errors = []
    if not non_empty_text(product.get("name")):
        errors.append("invalid name")
    if not non_empty_text(product.get("category")):
        errors.append("invalid category")
    if not is_valid_price(product.get("price")):
        errors.append(f"invalid price {product.get('price')!r}")
    if not is_valid_stock(product.get("stock")):
        errors.append(f"invalid stock {product.get('stock')!r}")
    return errors


def prepare_inventory(products):
    """
    Copy the products into a working inventory, dropping invalid products.
    Returns (inventory, problems). Problems are reported, never hidden.
    """
    if not isinstance(products, dict):
        return {}, [f"Products must be a dictionary, got {type(products).__name__}"]
    inventory = {}
    problems = []
    for product_id, product in products.items():
        errors = validate_product(product_id, product)
        if errors:
            problems.append(f"Product {product_id!r} skipped: " + "; ".join(errors))
        else:
            inventory[product_id] = dict(product)  # copy: original stays untouched
    return inventory, problems


def normalize_status(status):
    return status.strip().lower() if isinstance(status, str) else None


def validate_items(items, inventory):
    """
    Check every order line. Returns (errors, units) where units maps
    product_id -> total quantity (the same product on two lines is combined).
    """
    if not isinstance(items, list):
        return ["Order items must be a list"], {}
    if len(items) == 0:
        return ["Order is empty"], {}

    errors = []
    units = {}
    for position, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            errors.append(f"Item {position} is malformed (expected a dictionary)")
            continue
        product_id = item.get("product_id")
        quantity = item.get("quantity")
        if not isinstance(product_id, str) or product_id not in inventory:
            errors.append(f"Item {position}: unknown product ID {product_id!r}")
        elif validate_product(product_id, inventory[product_id]):
            # bad price/stock must never lead to a paid order or a stock change
            errors.append(f"Item {position}: product {product_id} has invalid catalog data")
        elif not is_positive_int(quantity):
            errors.append(f"Item {position}: quantity must be a positive whole number, got {quantity!r}")
        else:
            units[product_id] = units.get(product_id, 0) + quantity

    for product_id, quantity in units.items():
        available = inventory[product_id]["stock"]
        if quantity > available:
            errors.append(f"Insufficient stock for {product_id}: requested {quantity}, available {available}")

    # Integer cents cannot overflow, so this check is safe for any finite price.
    if calculate_subtotal_cents(units, inventory) > to_cents(MAX_ORDER_AMOUNT):
        errors.append(f"Order amount exceeds the maximum supported amount of ${MAX_ORDER_AMOUNT:,.2f}")
    return errors, units


def validate_order(order, inventory, seen_ids):
    """Return (errors, units, payment_status) for one order."""
    if not isinstance(order, dict):
        return [f"Malformed order: expected a dictionary, got {type(order).__name__}"], {}, None

    errors = []
    order_id = order.get("order_id")
    if not non_empty_text(order_id):
        errors.append("Missing or invalid order_id")
    elif order_id in seen_ids:
        errors.append(f"Duplicate order ID {order_id}")

    if not non_empty_text(order.get("customer")):
        errors.append("Missing or invalid customer name")

    status = normalize_status(order.get("payment_status"))
    if status not in VALID_PAYMENT_STATUSES:
        errors.append(f"Invalid payment status {order.get('payment_status')!r}")

    item_errors, units = validate_items(order.get("items"), inventory)
    return errors + item_errors, units, status


# ---------------------------------------------------------------------------
# 3. Calculations
# ---------------------------------------------------------------------------
def round_half_up(value):
    """Round a Decimal to a whole number, halves always go up (e.g. 1000.5 -> 1001)."""
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def to_cents(amount):
    """Convert dollars (int or float) to whole cents. str() keeps 0.1 as 0.1."""
    exact = Decimal(amount) if isinstance(amount, int) else Decimal(str(amount))
    return round_half_up(exact * CENTS_PER_DOLLAR)


def to_dollars(cents):
    return cents / CENTS_PER_DOLLAR


def add_money(*amounts):
    """*args helper: add any number of money amounts exactly (in cents)."""
    return to_dollars(sum(to_cents(amount) for amount in amounts))


def calculate_subtotal_cents(units, inventory):
    """price x quantity for every product, in cents. Unit price is rounded to cents first."""
    return sum(to_cents(inventory[pid]["price"]) * qty for pid, qty in units.items())


def calculate_subtotal(units, inventory):
    """Sum of price x quantity for every product in the order (dollars)."""
    return to_dollars(calculate_subtotal_cents(units, inventory))


def get_discount_rate(subtotal):
    for minimum, rate in DISCOUNT_TIERS:  # tiers are listed highest first
        if subtotal >= minimum:
            return rate
    return 0


def get_shipping_cost(subtotal):
    return 0 if subtotal >= FREE_SHIPPING_MIN else SHIPPING_FEE


def empty_amounts():
    return {"subtotal": 0.0, "discount": 0.0, "shipping": 0.0, "revenue": 0.0, "total": 0.0}


def calculate_order_amounts(units, inventory, include_shipping=True, apply_discount=True):
    subtotal_cents = calculate_subtotal_cents(units, inventory)
    subtotal = to_dollars(subtotal_cents)
    rate = Decimal(str(get_discount_rate(subtotal)))  # str() keeps 0.15 exactly 0.15
    discount_cents = round_half_up(rate * subtotal_cents) if apply_discount else 0
    shipping_cents = to_cents(get_shipping_cost(subtotal)) if include_shipping else 0
    revenue_cents = subtotal_cents - discount_cents  # merchandise after discount, no shipping
    return {
        "subtotal": subtotal,
        "discount": to_dollars(discount_cents),
        "shipping": to_dollars(shipping_cents),
        "revenue": to_dollars(revenue_cents),
        "total": to_dollars(revenue_cents + shipping_cents),  # what the customer pays (revenue + shipping)
    }


# ---------------------------------------------------------------------------
# 4. Order processing (business logic - the only place where stock changes)
# ---------------------------------------------------------------------------
def read_options(options):
    """Check the **kwargs given to the processor. Unknown/invalid options raise."""
    settings = dict(DEFAULT_OPTIONS)
    for key, value in options.items():
        if key not in DEFAULT_OPTIONS:
            raise ValueError(f"Unknown option: {key!r} (valid options: {', '.join(DEFAULT_OPTIONS)})")
        if not isinstance(value, bool):
            raise ValueError(f"Option {key!r} must be True or False, got {value!r}")
        settings[key] = value
    return settings


def describe_order(order):
    """Safe order_id and customer for results, even for malformed orders."""
    if not isinstance(order, dict):
        return "UNKNOWN", "UNKNOWN"
    order_id = order.get("order_id")
    customer = order.get("customer")
    return (order_id if non_empty_text(order_id) else "UNKNOWN",
            customer if non_empty_text(customer) else "UNKNOWN")


def make_result(order_id, customer, status, errors, units, amounts, items=None):
    result = {"order_id": order_id, "customer": customer, "status": status,
              "errors": errors, "units": units,
              "items": items if items is not None else []}
    result.update(amounts)
    return result


def reduce_stock(units, inventory):
    for product_id, quantity in units.items():
        inventory[product_id]["stock"] -= quantity


def process_order(order, inventory, seen_ids, **options):
    """
    Process ONE order. Options (**kwargs): include_shipping, apply_discount.
    - rejected: any validation error -> no stock change, no money
    - pending : valid but unpaid     -> no stock change, no revenue, ID NOT remembered
    - paid    : valid and paid       -> stock reduced, amounts calculated, ID remembered
    seen_ids holds the IDs of orders that were successfully processed (paid).
    """
    if not isinstance(seen_ids, set):  # checked first, before anything can change stock
        raise ValueError(f"seen_ids must be a set, got {type(seen_ids).__name__}")
    settings = read_options(options)
    errors, units, status = validate_order(order, inventory, seen_ids)
    order_id, customer = describe_order(order)

    if errors:
        return make_result(order_id, customer, "rejected", errors, {}, empty_amounts())

    # The order is valid here, so every item is a dictionary. Copy each one so
    # later changes to the caller's order cannot change this result.
    items = [dict(item) for item in order["items"]]
    amounts = empty_amounts()
    if status == "paid":
        amounts = calculate_order_amounts(units, inventory, **settings)
        reduce_stock(units, inventory)
        seen_ids.add(order_id)  # only a paid order is "processed": the ID can never be paid twice
    return make_result(order_id, customer, status, [], units, amounts, items)


def process_all_orders(inventory, orders, processed_ids=None, **options):
    """
    Process a list of orders in order. Returns a list of result dictionaries.
    processed_ids: optional set of already-processed (paid) order IDs. Pass the
    same set on every call to also reject duplicates across calls; it is updated here.
    """
    read_options(options)  # fail early on bad options, even with no orders
    if not isinstance(inventory, dict):
        raise ValueError(f"Inventory must be a dictionary, got {type(inventory).__name__}")
    if not isinstance(orders, list):
        raise ValueError(f"Orders must be a list, got {type(orders).__name__}")
    if processed_ids is None:
        processed_ids = set()  # Enclosing scope for handle_order below
    elif not isinstance(processed_ids, set):
        raise ValueError(f"processed_ids must be a set, got {type(processed_ids).__name__}")
    results = []

    def handle_order(order):
        # Local: `result`. Enclosing: processed_ids, results, inventory, options.
        # Global: process_order uses the constants. Built-in: none needed here.
        result = process_order(order, inventory, processed_ids, **options)
        results.append(result)

    for order in orders:
        handle_order(order)
    return results


# ---------------------------------------------------------------------------
# 5. Reporting (reads results only - never changes stock or orders)
# ---------------------------------------------------------------------------
def find_top(totals):
    """
    Return (names_in_first_place, best_value). Ties are all returned, sorted
    by name/ID so the output is always the same.
    """
    if not totals:
        return [], 0
    ranked = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    best = ranked[0][1]
    return [name for name, value in ranked if value == best], best


def build_report(results, inventory, low_stock_threshold=LOW_STOCK_THRESHOLD):
    if not is_valid_stock(low_stock_threshold):
        raise ValueError("low_stock_threshold must be a whole number >= 0")

    paid = [r for r in results if r["status"] == "paid"]

    # Set: unique customers who completed (paid) orders
    customers = {r["customer"] for r in paid}
    # Top customer = highest amount actually paid (order total, shipping included)
    spend = {c: add_money(*[r["total"] for r in paid if r["customer"] == c]) for c in customers}

    units_sold = {}
    for result in paid:
        for product_id, quantity in result["units"].items():
            units_sold[product_id] = units_sold.get(product_id, 0) + quantity

    top_customers, _ = find_top(spend)
    top_product_ids, top_units = find_top(units_sold)

    low_stock = sorted(
        [{"id": pid, "name": p["name"], "stock": p["stock"]}
         for pid, p in inventory.items() if p["stock"] <= low_stock_threshold],
        key=lambda p: (p["stock"], p["name"]),
    )

    return {
        "total_orders": len(results),
        "paid_orders": len(paid),
        "pending_orders": len([r for r in results if r["status"] == "pending"]),
        "rejected_orders": len([r for r in results if r["status"] == "rejected"]),
        "total_revenue": add_money(*[r["revenue"] for r in paid]),  # excludes shipping
        "total_discount": add_money(*[r["discount"] for r in paid]),
        "total_shipping": add_money(*[r["shipping"] for r in paid]),
        "top_customers": top_customers,
        "top_products": [inventory[pid]["name"] for pid in top_product_ids],
        "top_product_units": top_units,
        "low_stock": low_stock,
    }


def format_report(report):
    top_customer = ", ".join(report["top_customers"]) or "N/A"
    if len(report["top_customers"]) > 1:
        top_customer += " (tie)"

    top_product = ", ".join(report["top_products"]) or "N/A"
    if len(report["top_products"]) > 1:
        top_product += f" (tie, {report['top_product_units']} units each)"

    if report["low_stock"]:
        low_stock_lines = [f"- {p['name']} ({p['id']}): {p['stock']} left" for p in report["low_stock"]]
    else:
        low_stock_lines = ["None"]

    lines = [
        "========== SALES REPORT ==========",
        "",
        f"Total Orders: {report['total_orders']}",
        f"Paid Orders: {report['paid_orders']}",
        f"Pending Orders: {report['pending_orders']}",
        f"Rejected Orders: {report['rejected_orders']}",
        "",
        f"Total Revenue: ${report['total_revenue']:,.2f}",
        f"Total Discount: ${report['total_discount']:,.2f}",
        f"Total Shipping: ${report['total_shipping']:,.2f}",
        "",
        f"Top Customer: {top_customer}",
        f"Top Selling Product: {top_product}",
        "",
        "Low Stock Products:",
    ] + low_stock_lines + ["", "=================================="]
    return "\n".join(lines)


def print_order_results(results):
    print("Order processing results:")
    if not results:
        print("  (no orders to process)")
    for r in results:
        line = f"  {r['order_id']} ({r['customer']}): {r['status'].upper()}"
        if r["status"] == "paid":
            line += (f" | subtotal ${r['subtotal']:,.2f}, discount ${r['discount']:,.2f}, "
                     f"shipping ${r['shipping']:,.2f}, total ${r['total']:,.2f}")
        print(line)
        for error in r["errors"]:
            print(f"      - {error}")


def print_inventory(inventory):
    print("Inventory after processing:")
    for product_id, p in inventory.items():
        print(f"  {product_id}: {p['name']:<9} stock {p['stock']}")


# ---------------------------------------------------------------------------
# 6. Main
# ---------------------------------------------------------------------------
def main():
    products = get_starter_products()
    orders = get_starter_orders()

    inventory, problems = prepare_inventory(products)
    for problem in problems:
        print("WARNING:", problem)

    processed_ids = set()  # remembers paid order IDs for this run
    results = process_all_orders(inventory, orders, processed_ids,
                                 include_shipping=True, apply_discount=True)
    print_order_results(results)
    print()
    print_inventory(inventory)
    print()
    print(format_report(build_report(results, inventory)))


if __name__ == "__main__":
    main()