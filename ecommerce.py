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

Stock reservation: an accepted PENDING order reserves its quantities in a
`reservations` dictionary (order_id -> reservation). The real stock in the
inventory is NOT reduced until the order is paid. Every later order (pending or
paid) is checked against stock minus what other pending orders have reserved,
so pending orders can never promise more than is really available.
    - confirm_payment()      : reservation -> paid, stock is deducted once
    - cancel_pending_order() : reservation released, stock was never touched
    - expire_pending_order() : same as cancelling, reported as "expired"
A reservation can only be used once: after payment, cancellation or expiry it is
gone, so repeating any of these calls changes nothing. As with processed_ids,
pass the same dictionary to every call that should share reservations.

Persistent duplicate protection (optional): pass storage_path="some_file.json" to
process_order(), process_all_orders() or confirm_payment() and the IDs of
successfully PAID orders are also saved in that JSON file. Later runs load the file
first, so an ID that was paid before is rejected again. Without storage_path
nothing is read or written. Only paid IDs are saved (never pending or rejected
ones), and only after the stock was deducted. If saving fails, the stock is put
back and the order is rejected. A missing file simply means "nothing processed
yet"; an unreadable, corrupt or invalid file raises ValueError (and is never
overwritten) because treating it as empty would silently lose duplicate protection.
"""

import json
import os
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple, Union

# ---------------------------------------------------------------------------
# Type aliases. The data is plain dictionaries (no classes), so the aliases name
# what each dictionary holds. Anything that may be malformed user input is typed Any.
# Type hints are documentation for readers and tools only: nothing is checked at run time.
# ---------------------------------------------------------------------------
Number = Union[int, float]
Product = Dict[str, Any]              # {"name", "price", "category", "stock"}
Inventory = Dict[str, Product]        # product_id -> product
Item = Dict[str, Any]                 # {"product_id", "quantity"}
Order = Dict[str, Any]                # {"order_id", "customer", "items", "payment_status"}
Units = Dict[str, int]                # product_id -> total quantity
Amounts = Dict[str, float]            # subtotal, discount, shipping, revenue, total
Result = Dict[str, Any]               # outcome of processing one order
Reservation = Dict[str, Any]          # {"customer", "units", "items"}
Reservations = Dict[str, Reservation]  # order_id -> reservation
Report = Dict[str, Any]               # numbers of the sales report
Options = Dict[str, bool]             # include_shipping / apply_discount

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
def get_starter_products() -> Inventory:
    return {
        "P001": {"name": "Laptop", "price": 1200, "category": "Electronics", "stock": 10},
        "P002": {"name": "Mouse", "price": 25, "category": "Accessories", "stock": 50},
        "P003": {"name": "Keyboard", "price": 75, "category": "Accessories", "stock": 20},
        "P004": {"name": "Monitor", "price": 300, "category": "Electronics", "stock": 15},
    }


def build_order(order_id: str, customer: str, items: List[Tuple[str, int]], payment_status: str) -> Order:
    """Build an order dictionary. items is a list of (product_id, quantity)."""
    return {
        "order_id": order_id,
        "customer": customer,
        "items": [{"product_id": pid, "quantity": qty} for pid, qty in items],
        "payment_status": payment_status,
    }


def get_starter_orders() -> List[Order]:
    return [
        build_order("ORD001", "Ali", [("P001", 1), ("P002", 2)], "paid"),
        build_order("ORD002", "Ahmed", [("P003", 2), ("P004", 1)], "paid"),
        build_order("ORD003", "Ali", [("P002", 5)], "pending"),
    ]


# ---------------------------------------------------------------------------
# 2. Validation
# ---------------------------------------------------------------------------
def non_empty_text(value: Any) -> bool:
    return isinstance(value, str) and value.strip() != ""


def is_positive_int(value: Any) -> bool:
    # bool is a subclass of int in Python, so it must be excluded explicitly
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def is_valid_price(value: Any) -> bool:
    # 0 <= value < infinity is False for NaN, negatives and infinity (zero is allowed)
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf")


def is_valid_stock(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def validate_product(product_id: Any, product: Any) -> List[str]:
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


def prepare_inventory(products: Any) -> Tuple[Inventory, List[str]]:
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


def normalize_status(status: Any) -> Optional[str]:
    return status.strip().lower() if isinstance(status, str) else None


def reserved_units_for(reservations: Reservations, exclude_order_id: Any = None) -> Units:
    """Total quantity reserved per product by pending orders (one order can be left out)."""
    totals = {}
    for order_id, reservation in reservations.items():
        if order_id == exclude_order_id:
            continue
        for product_id, quantity in reservation["units"].items():
            totals[product_id] = totals.get(product_id, 0) + quantity
    return totals


def validate_items(items: Any, inventory: Inventory,
                   reserved_units: Optional[Units] = None) -> Tuple[List[str], Units]:
    """
    Check every order line. Returns (errors, units) where units maps
    product_id -> total quantity (the same product on two lines is combined).
    reserved_units: quantities already reserved by OTHER pending orders; they are
    not available to this order.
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

    reserved_units = reserved_units or {}
    for product_id, quantity in units.items():
        reserved = reserved_units.get(product_id, 0)
        available = max(0, inventory[product_id]["stock"] - reserved)
        if quantity > available:
            message = f"Insufficient stock for {product_id}: requested {quantity}, available {available}"
            if reserved:
                message += f" ({reserved} reserved by pending orders)"
            errors.append(message)

    # Integer cents cannot overflow, so this check is safe for any finite price.
    if calculate_subtotal_cents(units, inventory) > to_cents(MAX_ORDER_AMOUNT):
        errors.append(f"Order amount exceeds the maximum supported amount of ${MAX_ORDER_AMOUNT:,.2f}")
    return errors, units


def validate_order(order: Any, inventory: Inventory, seen_ids: Set[str],
                   reservations: Optional[Reservations] = None) -> Tuple[List[str], Units, Optional[str]]:
    """Return (errors, units, payment_status) for one order."""
    reservations = reservations if reservations is not None else {}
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

    if status == "pending" and non_empty_text(order_id) and order_id in reservations:
        errors.append(f"Order {order_id} already has stock reserved by a pending order")

    # This order's own reservation (if any) is not counted against it.
    reserved_units = reserved_units_for(reservations, order_id)
    item_errors, units = validate_items(order.get("items"), inventory, reserved_units)

    # Paying an order that is already reserved: it must be the SAME order (customer and items).
    if status == "paid" and non_empty_text(order_id) and order_id in reservations:
        reservation = reservations[order_id]
        if order.get("customer") != reservation["customer"]:
            errors.append(f"Order {order_id} does not match its pending reservation: customer is "
                          f"{order.get('customer')!r}, reserved for {reservation['customer']!r}")
        if not item_errors and units != reservation["units"]:
            errors.append(f"Order {order_id} does not match its pending reservation: requested "
                          f"{units}, reserved {reservation['units']}")
    return errors + item_errors, units, status


# ---------------------------------------------------------------------------
# 3. Calculations
# ---------------------------------------------------------------------------
def round_half_up(value: Decimal) -> int:
    """Round a Decimal to a whole number, halves always go up (e.g. 1000.5 -> 1001)."""
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def to_cents(amount: Number) -> int:
    """Convert dollars (int or float) to whole cents. str() keeps 0.1 as 0.1."""
    exact = Decimal(amount) if isinstance(amount, int) else Decimal(str(amount))
    return round_half_up(exact * CENTS_PER_DOLLAR)


def to_dollars(cents: int) -> float:
    return cents / CENTS_PER_DOLLAR


def add_money(*amounts: Number) -> float:
    """*args helper: add any number of money amounts exactly (in cents)."""
    return to_dollars(sum(to_cents(amount) for amount in amounts))


def calculate_subtotal_cents(units: Units, inventory: Inventory) -> int:
    """price x quantity for every product, in cents. Unit price is rounded to cents first."""
    return sum(to_cents(inventory[pid]["price"]) * qty for pid, qty in units.items())


def calculate_subtotal(units: Units, inventory: Inventory) -> float:
    """Sum of price x quantity for every product in the order (dollars)."""
    return to_dollars(calculate_subtotal_cents(units, inventory))


def get_discount_rate(subtotal: Number) -> Number:
    for minimum, rate in DISCOUNT_TIERS:  # tiers are listed highest first
        if subtotal >= minimum:
            return rate
    return 0


def get_shipping_cost(subtotal: Number) -> int:
    return 0 if subtotal >= FREE_SHIPPING_MIN else SHIPPING_FEE


def empty_amounts() -> Amounts:
    return {"subtotal": 0.0, "discount": 0.0, "shipping": 0.0, "revenue": 0.0, "total": 0.0}


def calculate_order_amounts(units: Units, inventory: Inventory, include_shipping: bool = True,
                            apply_discount: bool = True) -> Amounts:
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
def read_options(options: Dict[str, Any]) -> Options:
    """Check the **kwargs given to the processor. Unknown/invalid options raise."""
    settings = dict(DEFAULT_OPTIONS)
    for key, value in options.items():
        if key not in DEFAULT_OPTIONS:
            raise ValueError(f"Unknown option: {key!r} (valid options: {', '.join(DEFAULT_OPTIONS)})")
        if not isinstance(value, bool):
            raise ValueError(f"Option {key!r} must be True or False, got {value!r}")
        settings[key] = value
    return settings


def describe_order(order: Any) -> Tuple[str, str]:
    """Safe order_id and customer for results, even for malformed orders."""
    if not isinstance(order, dict):
        return "UNKNOWN", "UNKNOWN"
    order_id = order.get("order_id")
    customer = order.get("customer")
    return (order_id if non_empty_text(order_id) else "UNKNOWN",
            customer if non_empty_text(customer) else "UNKNOWN")


def make_result(order_id: str, customer: str, status: str, errors: List[str], units: Units,
                amounts: Amounts, items: Optional[List[Item]] = None) -> Result:
    result = {"order_id": order_id, "customer": customer, "status": status,
              "errors": errors, "units": units,
              "items": items if items is not None else []}
    result.update(amounts)
    return result


def reduce_stock(units: Units, inventory: Inventory) -> None:
    for product_id, quantity in units.items():
        inventory[product_id]["stock"] -= quantity


def reserve_stock(order_id: str, customer: str, units: Units, items: List[Item],
                  reservations: Reservations) -> None:
    """Reserve the quantities of an accepted pending order. The inventory is NOT changed."""
    reservations[order_id] = {"customer": customer, "units": dict(units), "items": items}


def release_pending_order(order_id: Any, reservations: Reservations, new_status: str) -> Result:
    """
    Remove one reservation (used for cancelling and expiring). It never receives the
    inventory, so it cannot change stock. Releasing the same order twice does nothing.
    """
    if not isinstance(reservations, dict):
        raise ValueError(f"reservations must be a dictionary, got {type(reservations).__name__}")
    if not non_empty_text(order_id) or order_id not in reservations:
        return {"order_id": order_id if non_empty_text(order_id) else "UNKNOWN", "customer": "UNKNOWN",
                "status": "unchanged", "units": {},
                "errors": [f"No active reservation for order {order_id!r}"]}
    reservation = reservations.pop(order_id)
    return {"order_id": order_id, "customer": reservation["customer"], "status": new_status,
            "units": reservation["units"], "errors": []}


def check_storage_path(storage_path: Any) -> str:
    if not isinstance(storage_path, str) or storage_path.strip() == "":
        raise ValueError(f"storage_path must be a non-empty text path, got {storage_path!r}")
    return storage_path


def load_processed_ids(storage_path: Any) -> Set[str]:
    """
    Read the saved paid order IDs from the JSON file and return them as a set.
    File format: {"processed_order_ids": ["ORD001", "ORD002"]}
    A missing file means nothing was processed yet (empty set). A file that cannot be read,
    is not valid JSON or has the wrong contents raises ValueError: it is never ignored.
    """
    path = check_storage_path(storage_path)
    try:
        with open(path, "r", encoding="utf-8") as file:
            text = file.read()
    except FileNotFoundError:
        return set()
    except (OSError, UnicodeDecodeError) as error:
        raise ValueError(f"Cannot read processed-ID file {path!r}: {error}")
    try:
        data = json.loads(text)
    except ValueError:
        raise ValueError(f"Processed-ID file {path!r} is not valid JSON. "
                         "Fix or remove it; it was left unchanged.")
    if (not isinstance(data, dict) or set(data) != {"processed_order_ids"}
            or not isinstance(data["processed_order_ids"], list)
            or not all(non_empty_text(order_id) for order_id in data["processed_order_ids"])):
        raise ValueError(f"Processed-ID file {path!r} has invalid contents: expected "
                         '{"processed_order_ids": ["ORD001", ...]} with non-empty text IDs. '
                         "It was left unchanged.")
    return set(data["processed_order_ids"])


def save_processed_ids(storage_path: Any, order_ids: Iterable[str]) -> None:
    """
    Write the order IDs to the JSON file safely: the data goes to a temporary file in the same
    folder first and then replaces the real file in one step, so an interrupted write can never
    leave a half-written file behind. Raises OSError if the file cannot be written.
    """
    path = check_storage_path(storage_path)
    folder = os.path.dirname(os.path.abspath(path))
    handle, temp_path = tempfile.mkstemp(dir=folder, prefix=".processed_ids_", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            json.dump({"processed_order_ids": sorted(order_ids)}, file, indent=2)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    finally:
        if os.path.exists(temp_path):  # only left over when something above failed
            try:
                os.remove(temp_path)
            except OSError:
                pass  # the real error is already being raised; a stray temp file is harmless


def persist_paid_order(order_id: str, units: Units, inventory: Inventory, storage_path: Optional[str],
                       stored_ids: Set[str]) -> Optional[str]:
    """
    Save a newly paid order ID (stored_ids + order_id). Returns None when saved (or when no
    storage_path is used). If saving fails the stock that was just deducted is put back and
    the error text is returned, so the caller can reject the order with nothing half-done.
    """
    if storage_path is None:
        return None
    try:
        save_processed_ids(storage_path, stored_ids | {order_id})
    except OSError as error:
        for product_id, quantity in units.items():
            inventory[product_id]["stock"] += quantity
        return f"Could not save processed order ID {order_id}: {error}"
    return None


def process_order(order: Any, inventory: Inventory, seen_ids: Set[str],
                  reservations: Optional[Reservations] = None, storage_path: Optional[str] = None,
                  **options: Any) -> Result:
    """
    Process ONE order. Options (**kwargs): include_shipping, apply_discount.
    - rejected: any validation error -> no stock change, no money
    - pending : valid but unpaid     -> stock RESERVED (inventory unchanged), no revenue,
                                        ID NOT remembered
    - paid    : valid and paid       -> stock reduced, amounts calculated, ID remembered,
                                        this order's own reservation (if any) is used up; the
                                        customer and items must match that reservation
    seen_ids holds the IDs of orders that were successfully processed (paid).
    reservations holds the stock reserved by pending orders (see module docstring);
    if it is not given, nothing is remembered between calls.
    storage_path: optional JSON file with the IDs of paid orders. Its IDs are added to
    seen_ids first, and a newly paid ID is saved there (see module docstring).
    """
    if not isinstance(seen_ids, set):  # checked first, before anything can change stock
        raise ValueError(f"seen_ids must be a set, got {type(seen_ids).__name__}")
    if reservations is None:
        reservations = {}
    elif not isinstance(reservations, dict):
        raise ValueError(f"reservations must be a dictionary, got {type(reservations).__name__}")
    settings = read_options(options)
    stored_ids = set()
    if storage_path is not None:
        stored_ids = load_processed_ids(storage_path)  # raises ValueError for a bad file
        seen_ids.update(stored_ids)
    errors, units, status = validate_order(order, inventory, seen_ids, reservations)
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
        save_error = persist_paid_order(order_id, units, inventory, storage_path, stored_ids)
        if save_error:  # not saved: the stock was put back, nothing else has been changed
            return make_result(order_id, customer, "rejected", [save_error], {}, empty_amounts())
        reservations.pop(order_id, None)  # this order's own reservation is used up by the payment
        seen_ids.add(order_id)  # only a paid order is "processed": the ID can never be paid twice
    elif status == "pending":
        reserve_stock(order_id, customer, units, items, reservations)
    return make_result(order_id, customer, status, [], units, amounts, items)


def process_all_orders(inventory: Inventory, orders: List[Any], processed_ids: Optional[Set[str]] = None,
                       reservations: Optional[Reservations] = None, storage_path: Optional[str] = None,
                       **options: Any) -> List[Result]:
    """
    Process a list of orders in order. Returns a list of result dictionaries.
    processed_ids: optional set of already-processed (paid) order IDs. Pass the
    same set on every call to also reject duplicates across calls; it is updated here.
    reservations: optional dictionary of stock reserved by pending orders. Pass the
    same dictionary on every call to keep reservations across calls; it is updated here.
    storage_path: optional JSON file of paid order IDs (see module docstring). Its IDs are
    loaded into processed_ids first and every newly paid ID is saved.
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
    if reservations is None:
        reservations = {}  # Enclosing scope for handle_order below
    elif not isinstance(reservations, dict):
        raise ValueError(f"reservations must be a dictionary, got {type(reservations).__name__}")
    if storage_path is not None:
        processed_ids.update(load_processed_ids(storage_path))  # fail early on a bad file
    results = []

    def handle_order(order: Any) -> None:
        # Local: `result`. Enclosing: processed_ids, reservations, results, inventory, options.
        # Global: process_order uses the constants. Built-in: none needed here.
        result = process_order(order, inventory, processed_ids, reservations, storage_path, **options)
        results.append(result)

    for order in orders:
        handle_order(order)
    return results


def confirm_payment(order_id: Any, inventory: Inventory, seen_ids: Set[str], reservations: Reservations,
                    storage_path: Optional[str] = None, **options: Any) -> Result:
    """
    A pending order has been paid: turn its reservation into a paid order and
    deduct the reserved stock from the inventory, exactly once.
    Returns a result like process_order(). If there is no active reservation (never
    reserved, cancelled, expired or already paid), the order is already processed, or
    the stock is no longer there, the result is "rejected" and nothing is changed.
    storage_path: optional JSON file of paid order IDs; the paid ID is saved there (and if
    that fails the order stays reserved and unpaid).
    """
    if not isinstance(seen_ids, set):
        raise ValueError(f"seen_ids must be a set, got {type(seen_ids).__name__}")
    if not isinstance(reservations, dict):
        raise ValueError(f"reservations must be a dictionary, got {type(reservations).__name__}")
    if not isinstance(inventory, dict):
        raise ValueError(f"Inventory must be a dictionary, got {type(inventory).__name__}")
    settings = read_options(options)
    stored_ids = set()
    if storage_path is not None:
        stored_ids = load_processed_ids(storage_path)  # raises ValueError for a bad file
        seen_ids.update(stored_ids)

    if not non_empty_text(order_id):
        return make_result("UNKNOWN", "UNKNOWN", "rejected", ["Missing or invalid order_id"], {}, empty_amounts())
    if order_id in seen_ids:
        return make_result(order_id, "UNKNOWN", "rejected",
                           [f"Duplicate order ID {order_id}: already processed"], {}, empty_amounts())
    reservation = reservations.get(order_id)
    if reservation is None:
        return make_result(order_id, "UNKNOWN", "rejected",
                           [f"No active reservation for order {order_id!r}"], {}, empty_amounts())

    # Check again against the current inventory (other orders' reservations still count).
    errors, units = validate_items(reservation["items"], inventory, reserved_units_for(reservations, order_id))
    if errors:  # the reservation is kept so the caller can still cancel it
        return make_result(order_id, reservation["customer"], "rejected", errors, {}, empty_amounts())

    amounts = calculate_order_amounts(units, inventory, **settings)
    reduce_stock(units, inventory)
    save_error = persist_paid_order(order_id, units, inventory, storage_path, stored_ids)
    if save_error:  # not saved: the stock was put back and the reservation is kept
        return make_result(order_id, reservation["customer"], "rejected", [save_error], {}, empty_amounts())
    del reservations[order_id]  # a reservation can be used only once
    seen_ids.add(order_id)
    return make_result(order_id, reservation["customer"], "paid", [], units, amounts, reservation["items"])


def cancel_pending_order(order_id: Any, reservations: Reservations) -> Result:
    """Cancel a pending order: its reservation is released. Real stock was never reduced."""
    return release_pending_order(order_id, reservations, "cancelled")


def expire_pending_order(order_id: Any, reservations: Reservations) -> Result:
    """Expire a pending order (unpaid in time): its reservation is released like a cancellation."""
    return release_pending_order(order_id, reservations, "expired")


# ---------------------------------------------------------------------------
# 5. Reporting (reads results only - never changes stock or orders)
# ---------------------------------------------------------------------------
def find_top(totals: Dict[str, Number]) -> Tuple[List[str], Number]:
    """
    Return (names_in_first_place, best_value). Ties are all returned, sorted
    by name/ID so the output is always the same.
    """
    if not totals:
        return [], 0
    ranked = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    best = ranked[0][1]
    return [name for name, value in ranked if value == best], best


def build_report(results: List[Result], inventory: Inventory,
                 low_stock_threshold: int = LOW_STOCK_THRESHOLD) -> Report:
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


def format_report(report: Report) -> str:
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


def print_order_results(results: List[Result]) -> None:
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


def print_inventory(inventory: Inventory) -> None:
    print("Inventory after processing:")
    for product_id, p in inventory.items():
        print(f"  {product_id}: {p['name']:<9} stock {p['stock']}")


# ---------------------------------------------------------------------------
# 6. Main
# ---------------------------------------------------------------------------
def main() -> None:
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