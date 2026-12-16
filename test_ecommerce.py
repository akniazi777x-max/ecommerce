"""Tests for ecommerce.py. Run with:  python test_ecommerce.py"""

import ecommerce
from ecommerce import (
    add_money, build_order, build_report, format_report, get_discount_rate,
    get_shipping_cost, get_starter_orders, get_starter_products,
    prepare_inventory, process_all_orders, process_order,
)


def fresh_inventory():
    inventory, problems = prepare_inventory(get_starter_products())
    assert problems == []
    return inventory


def run(orders, inventory=None, **options):
    """Process orders on a fresh (or given) inventory. Returns (results, inventory)."""
    if inventory is None:
        inventory = fresh_inventory()
    return process_all_orders(inventory, orders, **options), inventory


def stocks(inventory):
    return {pid: p["stock"] for pid, p in inventory.items()}


# ---------------------------------------------------------------- starter run
def test_starter_data_full_run():
    results, inv = run(get_starter_orders())
    assert [r["status"] for r in results] == ["paid", "paid", "pending"]
    # ORD001: 1200 + 50 = 1250, 15% = 187.50, free shipping, total 1062.50
    assert (results[0]["subtotal"], results[0]["discount"], results[0]["shipping"],
            results[0]["total"]) == (1250, 187.5, 0, 1062.5)
    # ORD002: 150 + 300 = 450, 5% = 22.50, shipping 20, total 447.50
    assert (results[1]["subtotal"], results[1]["discount"], results[1]["shipping"],
            results[1]["total"]) == (450, 22.5, 20, 447.5)
    assert stocks(inv) == {"P001": 9, "P002": 48, "P003": 18, "P004": 14}
    report = build_report(results, inv)
    assert report["total_revenue"] == 1490.0       # merchandise after discount: 1062.50 + 427.50 (no shipping)
    assert report["total_discount"] == 210.0
    assert report["total_shipping"] == 20.0
    assert report["top_customers"] == ["Ali"]
    assert [p["name"] for p in report["low_stock"]] == ["Laptop"]


def test_original_starter_data_not_changed():
    products = get_starter_products()
    inventory, _ = prepare_inventory(products)
    process_all_orders(inventory, get_starter_orders())
    assert products == get_starter_products()
    assert products["P001"]["stock"] == 10


# ------------------------------------------------------- discount / shipping
def test_discount_tiers_and_boundaries():
    cases = [(0, 0), (199.99, 0), (200, 0.05), (499.99, 0.05),
             (500, 0.10), (999.99, 0.10), (1000, 0.15), (5000, 0.15)]
    for subtotal, rate in cases:
        assert get_discount_rate(subtotal) == rate, subtotal


def test_shipping_boundaries():
    assert get_shipping_cost(499.99) == 20
    assert get_shipping_cost(500) == 0
    assert get_shipping_cost(0) == 20


def test_kwargs_options():
    order = [build_order("A1", "Ali", [("P001", 1)], "paid")]  # subtotal 1200
    both, _ = run(order)
    assert (both[0]["discount"], both[0]["shipping"], both[0]["total"]) == (180.0, 0.0, 1020.0)

    no_disc, _ = run(order, apply_discount=False)
    assert (no_disc[0]["discount"], no_disc[0]["total"]) == (0.0, 1200.0)

    small = [build_order("A2", "Ali", [("P002", 1)], "paid")]  # subtotal 25
    with_ship, _ = run(small)
    no_ship, _ = run(small, include_shipping=False)
    assert with_ship[0]["shipping"] == 20 and with_ship[0]["total"] == 45
    assert no_ship[0]["shipping"] == 0 and no_ship[0]["total"] == 25


def test_bad_options_raise():
    for options in ({"colour": True}, {"include_shipping": "yes"}):
        try:
            run([], **options)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {options}")


def test_add_money_args():
    assert add_money() == 0
    assert add_money(0.1, 0.2) == 0.3
    assert add_money(1, 2, 3, 4.5) == 10.5


# ----------------------------------------------------------- required edge cases
def test_1_unknown_product():
    results, inv = run([build_order("E1", "Ali", [("P999", 1)], "paid")])
    assert results[0]["status"] == "rejected"
    assert "unknown product" in results[0]["errors"][0]
    assert stocks(inv) == stocks(fresh_inventory())


def test_2_zero_quantity():
    results, inv = run([build_order("E2", "Ali", [("P001", 0)], "paid")])
    assert results[0]["status"] == "rejected" and stocks(inv) == stocks(fresh_inventory())


def test_3_negative_quantity():
    results, inv = run([build_order("E3", "Ali", [("P001", -3)], "paid")])
    assert results[0]["status"] == "rejected" and stocks(inv) == stocks(fresh_inventory())


def test_4_quantity_over_stock():
    results, inv = run([build_order("E4", "Ali", [("P001", 11)], "paid")])
    assert results[0]["status"] == "rejected"
    assert "Insufficient stock" in results[0]["errors"][0]
    assert inv["P001"]["stock"] == 10


def test_4b_same_product_on_two_lines_is_combined():
    results, inv = run([build_order("E4B", "Ali", [("P001", 6), ("P001", 6)], "paid")])
    assert results[0]["status"] == "rejected" and inv["P001"]["stock"] == 10


def test_4c_stock_runs_out_across_orders():
    orders = [build_order("S1", "Ali", [("P001", 10)], "paid"),
              build_order("S2", "Ahmed", [("P001", 1)], "paid")]
    results, inv = run(orders)
    assert [r["status"] for r in results] == ["paid", "rejected"]
    assert inv["P001"]["stock"] == 0


def test_5_empty_order():
    results, _ = run([build_order("E5", "Ali", [], "paid")])
    assert results[0]["status"] == "rejected" and results[0]["errors"] == ["Order is empty"]


def test_6_invalid_payment_status():
    for bad in ("refunded", "", None, 5, "PAID?"):
        results, inv = run([build_order("E6", "Ali", [("P002", 1)], bad)])
        assert results[0]["status"] == "rejected", bad
        assert stocks(inv) == stocks(fresh_inventory())


def test_6b_payment_status_case_insensitive():
    results, _ = run([build_order("E6B", "Ali", [("P002", 1)], " PAID ")])
    assert results[0]["status"] == "paid"


def test_7_empty_products_dictionary():
    inventory, problems = prepare_inventory({})
    assert inventory == {} and problems == []
    results = process_all_orders(inventory, get_starter_orders())
    assert [r["status"] for r in results] == ["rejected"] * 3
    report = build_report(results, inventory)
    assert report["rejected_orders"] == 3 and report["total_revenue"] == 0
    assert "N/A" in format_report(report)


def test_8_empty_orders_list():
    results, inv = run([])
    assert results == []
    report = build_report(results, inv)
    assert report["total_orders"] == 0 and report["top_customers"] == []
    assert report["top_products"] == []
    assert "Total Orders: 0" in format_report(report)


def test_9_multiple_orders_same_customer():
    orders = [build_order("M1", "Ali", [("P002", 10)], "paid"),       # 250 -> 5%: 237.50
              build_order("M2", "Ali", [("P003", 4)], "paid"),        # 300 -> 5%: 285
              build_order("M3", "Ahmed", [("P004", 1)], "paid")]      # 300 -> 5%: 285+20
    results, inv = run(orders)
    report = build_report(results, inv)
    assert report["top_customers"] == ["Ali"]
    assert inv["P002"]["stock"] == 40 and inv["P003"]["stock"] == 16


def test_10_ties_in_top_selling_product():
    orders = [build_order("T1", "Ali", [("P002", 2), ("P003", 2)], "paid")]
    results, inv = run(orders)
    report = build_report(results, inv)
    assert report["top_products"] == ["Mouse", "Keyboard"]    # sorted by product ID
    assert "(tie, 2 units each)" in format_report(report)


def test_10b_tie_between_customers():
    orders = [build_order("C1", "Zed", [("P004", 1)], "paid"),
              build_order("C2", "Amy", [("P004", 1)], "paid")]
    results, inv = run(orders)
    assert build_report(results, inv)["top_customers"] == ["Amy", "Zed"]


def test_11_no_low_stock_products():
    results, inv = run([])
    assert build_report(results, inv, low_stock_threshold=0)["low_stock"] == []
    assert "None" in format_report(build_report(results, inv, low_stock_threshold=0))


def test_12_duplicate_order_ids():
    orders = [build_order("D1", "Ali", [("P002", 2)], "paid"),
              build_order("D1", "Ali", [("P002", 2)], "paid"),       # exact duplicate
              build_order("D1", "Bob", [("P003", 1)], "paid")]       # same ID, other data
    results, inv = run(orders)
    assert [r["status"] for r in results] == ["paid", "rejected", "rejected"]
    assert "Duplicate" in results[1]["errors"][0]
    assert inv["P002"]["stock"] == 48 and inv["P003"]["stock"] == 20  # reduced only once


def test_12b_pending_then_paid_same_id_is_duplicate():
    # UPDATED for teacher requirement #1: a pending order is NOT "processed", so
    # the same ID may later complete as paid - exactly once (old expectation was
    # ["pending", "rejected"] and stock 50).
    orders = [build_order("D2", "Ali", [("P002", 1)], "pending"),
              build_order("D2", "Ali", [("P002", 1)], "paid"),
              build_order("D2", "Ali", [("P002", 1)], "paid")]
    results, inv = run(orders)
    assert [r["status"] for r in results] == ["pending", "paid", "rejected"]
    assert inv["P002"]["stock"] == 49


def test_13_malformed_orders_do_not_crash():
    bad_orders = [
        None, "ORD", 42, [], {},
        {"order_id": "B1"},
        {"order_id": "B2", "customer": "Ali", "payment_status": "paid"},
        {"order_id": "B3", "customer": "Ali", "payment_status": "paid", "items": "P001"},
        {"order_id": "B4", "customer": "Ali", "payment_status": "paid", "items": ["P001"]},
        {"order_id": "B5", "customer": "Ali", "payment_status": "paid", "items": [{}]},
        {"order_id": "B6", "customer": "", "payment_status": "paid",
         "items": [{"product_id": "P001", "quantity": 1}]},
        {"order_id": ["B7"], "customer": "Ali", "payment_status": "paid",
         "items": [{"product_id": "P001", "quantity": 1}]},
        {"order_id": "B8", "customer": "Ali", "payment_status": "paid",
         "items": [{"product_id": ["P001"], "quantity": 1}]},
    ]
    for bad_quantity in ("2", 1.5, True, None, float("nan")):
        bad_orders.append({"order_id": "Q", "customer": "Ali", "payment_status": "paid",
                           "items": [{"product_id": "P001", "quantity": bad_quantity}]})
    results, inv = run(bad_orders)
    assert len(results) == len(bad_orders)
    assert all(r["status"] == "rejected" and r["errors"] for r in results)
    assert stocks(inv) == stocks(fresh_inventory())


def test_13b_orders_not_a_list():
    for bad in (None, "orders", {"a": 1}, 5):
        try:
            process_all_orders(fresh_inventory(), bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad!r}")


def test_14_invalid_prices_and_stock():
    products = {
        "G1": {"name": "Good", "price": 10, "category": "Misc", "stock": 5},
        "B1": {"name": "NegPrice", "price": -5, "category": "Misc", "stock": 5},
        "B2": {"name": "ZeroPrice", "price": 0, "category": "Misc", "stock": 5},  # valid: zero is allowed
        "B3": {"name": "StrPrice", "price": "10", "category": "Misc", "stock": 5},
        "B4": {"name": "NanPrice", "price": float("nan"), "category": "Misc", "stock": 5},
        "B5": {"name": "BoolPrice", "price": True, "category": "Misc", "stock": 5},
        "B6": {"name": "NegStock", "price": 10, "category": "Misc", "stock": -1},
        "B7": {"name": "FloatStock", "price": 10, "category": "Misc", "stock": 2.5},
        "B8": {"name": "StrStock", "price": 10, "category": "Misc", "stock": "5"},
        "B9": {"name": "NoStock", "price": 10, "category": "Misc"},
        "B10": "not a dict",
        "B11": {"name": "", "price": 10, "category": "Misc", "stock": 1},
    }
    inventory, problems = prepare_inventory(products)
    assert list(inventory) == ["G1", "B2"]          # a price of exactly 0 is valid
    assert len(problems) == 10                      # every other bad product is reported
    results = process_all_orders(inventory, [build_order("X1", "Ali", [("B1", 1)], "paid"),
                                             build_order("X2", "Ali", [("G1", 1)], "paid"),
                                             build_order("X3", "Ali", [("B2", 1)], "paid")])
    assert [r["status"] for r in results] == ["rejected", "paid", "paid"]
    assert results[2]["subtotal"] == 0 and inventory["B2"]["stock"] == 4
    for bad in (None, [], "products", 7):
        inv, problems = prepare_inventory(bad)
        assert inv == {} and len(problems) == 1


# ------------------------------------------------------- inventory guarantees
def test_pending_and_rejected_never_reduce_stock():
    orders = [build_order("P1", "Ali", [("P002", 5)], "pending"),
              build_order("P2", "Ali", [("P002", 500)], "paid"),
              build_order("P3", "Ali", [("P002", 5)], "bogus")]
    results, inv = run(orders)
    assert [r["status"] for r in results] == ["pending", "rejected", "rejected"]
    assert stocks(inv) == stocks(fresh_inventory())
    report = build_report(results, inv)
    assert report["total_revenue"] == 0 and report["total_shipping"] == 0
    assert report["total_discount"] == 0


def test_report_counts_add_up():
    results, inv = run(get_starter_orders() + [build_order("Z", "X", [], "paid")])
    r = build_report(results, inv)
    assert r["total_orders"] == r["paid_orders"] + r["pending_orders"] + r["rejected_orders"] == 4


# =========================================================================
# Regression tests added for the teacher's review
# =========================================================================
def money_inventory(*prices, stock=100):
    """Inventory with products M1, M2, ... at the given prices (for money tests)."""
    products = {f"M{i}": {"name": f"Item{i}", "price": price, "category": "Test", "stock": stock}
                for i, price in enumerate(prices, start=1)}
    inventory, problems = prepare_inventory(products)
    assert problems == []
    return inventory


# ---- 1. duplicate order processing ----------------------------------------
def test_dup_paid_order_rejected_across_calls():
    inv = fresh_inventory()
    processed = set()
    first = process_all_orders(inv, [build_order("X1", "Ali", [("P002", 2)], "paid")], processed)
    again = process_all_orders(inv, [build_order("X1", "Ali", [("P002", 2)], "paid")], processed)
    assert first[0]["status"] == "paid" and again[0]["status"] == "rejected"
    assert "Duplicate" in again[0]["errors"][0]
    assert inv["P002"]["stock"] == 48          # reduced once, not twice
    assert processed == {"X1"}


def test_dup_pending_is_not_marked_processed():
    inv = fresh_inventory()
    processed = set()
    results = process_all_orders(inv, [build_order("X2", "Ali", [("P002", 1)], "pending")], processed)
    assert results[0]["status"] == "pending"
    assert processed == set()                  # pending IDs are never remembered


def test_dup_pending_then_paid_across_calls_completes_once():
    inv = fresh_inventory()
    processed = set()
    pending = process_all_orders(inv, [build_order("X3", "Ali", [("P002", 3)], "pending")], processed)
    paid = process_all_orders(inv, [build_order("X3", "Ali", [("P002", 3)], "paid")], processed)
    third = process_all_orders(inv, [build_order("X3", "Ali", [("P002", 3)], "paid")], processed)
    fourth = process_all_orders(inv, [build_order("X3", "Ali", [("P002", 3)], "pending")], processed)
    assert [pending[0]["status"], paid[0]["status"]] == ["pending", "paid"]
    assert third[0]["status"] == "rejected" and fourth[0]["status"] == "rejected"
    assert inv["P002"]["stock"] == 47          # reduced exactly once (50 - 3)


def test_dup_rejected_order_is_not_marked_processed():
    inv = fresh_inventory()
    processed = set()
    too_big = build_order("X4", "Ali", [("P001", 99)], "paid")
    fixed = build_order("X4", "Ali", [("P001", 1)], "paid")
    results = process_all_orders(inv, [too_big, fixed], processed)
    assert [r["status"] for r in results] == ["rejected", "paid"]
    assert inv["P001"]["stock"] == 9


def test_dup_rejected_before_stock_is_deducted():
    inv = fresh_inventory()
    orders = [build_order("X5", "Ali", [("P003", 2)], "paid"),
              build_order("X5", "Bob", [("P003", 18)], "paid")]    # would fit in stock, still a duplicate
    results, _ = run(orders, inv)
    assert [r["status"] for r in results] == ["paid", "rejected"]
    assert inv["P003"]["stock"] == 18


def test_dup_processed_ids_must_be_a_set():
    for bad in ([], {}, "X1", 5):
        try:
            process_all_orders(fresh_inventory(), [], bad)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {bad!r}")


# ---- 2. malformed orders never stop the batch -------------------------------
def test_malformed_batch_with_valid_orders_before_and_after():
    good = lambda oid, qty: build_order(oid, "Ali", [("P002", qty)], "paid")
    orders = [good("V1", 1), None, 42, "ORD", 3.5, [], (), {}, True,
              good("V2", 2),
              {"order_id": "V3x", "customer": "Ali", "payment_status": "paid", "items": None},
              {"order_id": "V4x", "customer": "Ali", "payment_status": "paid", "items": [None, 7, "P001"]},
              good("V3", 3)]
    results, inv = run(orders)
    assert len(results) == len(orders)
    paid_ids = [r["order_id"] for r in results if r["status"] == "paid"]
    assert paid_ids == ["V1", "V2", "V3"]
    assert inv["P002"]["stock"] == 50 - 1 - 2 - 3
    report = build_report(results, inv)
    assert (report["paid_orders"], report["rejected_orders"]) == (3, 10)


def test_malformed_order_results_are_safe():
    for bad in (None, 42, "text", 3.5, [], (), {}, True, object()):
        result = process_order(bad, fresh_inventory(), set())
        assert result["status"] == "rejected" and result["errors"]
        assert result["order_id"] == "UNKNOWN" and result["customer"] == "UNKNOWN"
        assert result["subtotal"] == 0 and result["total"] == 0


def test_product_id_must_be_a_string():
    for bad_id in (1, 1.5, None, True, ["P001"], {"P001": 1}, ("P001",), {"P001"}, b"P001"):
        orders = [build_order("G1", "Ali", [("P002", 1)], "paid"),
                  {"order_id": "BAD", "customer": "Ali", "payment_status": "paid",
                   "items": [{"product_id": bad_id, "quantity": 1}]},
                  build_order("G2", "Ali", [("P002", 1)], "paid")]
        results, inv = run(orders)
        assert [r["status"] for r in results] == ["paid", "rejected", "paid"], bad_id
        assert inv["P002"]["stock"] == 48


# ---- 3. results are protected from later input changes -----------------------
def test_results_do_not_change_when_input_order_changes():
    order = build_order("IM1", "Ali", [("P001", 1), ("P002", 2)], "paid")
    inv = fresh_inventory()
    results = process_all_orders(inv, [order])
    results_before = repr(results)
    report_before = format_report(build_report(results, inv))

    # change everything that could be shared with the original input
    order["items"][0]["quantity"] = 999
    order["items"][0]["product_id"] = "P004"
    order["items"][1]["quantity"] = 0
    order["items"].append({"product_id": "P003", "quantity": 5})
    order["customer"] = "Mallory"
    order["payment_status"] = "pending"
    order["order_id"] = "CHANGED"

    assert repr(results) == results_before
    assert format_report(build_report(results, inv)) == report_before
    assert results[0]["items"] == [{"product_id": "P001", "quantity": 1},
                                   {"product_id": "P002", "quantity": 2}]


def test_result_items_are_independent_copies():
    order = build_order("IM2", "Ali", [("P002", 2)], "pending")
    results, _ = run([order])
    assert results[0]["items"] == order["items"]
    assert results[0]["items"] is not order["items"]
    assert results[0]["items"][0] is not order["items"][0]


# ---- 4. catalog data ----------------------------------------------------------
def test_invalid_catalog_values_never_become_paid_orders():
    bad_prices = [float("nan"), float("inf"), float("-inf"), -1, -0.01, "10", None, True, [10], {}]
    bad_stocks = [-1, 2.5, "5", None, True, False, float("nan"), float("inf"), [5]]
    raw = {}
    for i, price in enumerate(bad_prices):
        raw[f"BP{i}"] = {"name": "x", "price": price, "category": "c", "stock": 5}
    for i, stock in enumerate(bad_stocks):
        raw[f"BS{i}"] = {"name": "x", "price": 10, "category": "c", "stock": stock}
    snapshot = repr(raw)
    # Passed straight to the processor (skipping prepare_inventory) on purpose.
    orders = [build_order(f"O-{pid}", "Ali", [(pid, 1)], "paid") for pid in raw]
    results = process_all_orders(raw, orders)
    assert all(r["status"] == "rejected" for r in results)
    assert all("invalid catalog data" in r["errors"][0] for r in results)
    assert repr(raw) == snapshot               # no stock was deducted
    assert build_report(results, {})["total_revenue"] == 0    # nothing was paid


def test_prepare_inventory_rejects_nan_infinity_negative_and_bad_types():
    inventory, problems = prepare_inventory({
        "OK": {"name": "Ok", "price": 0.5, "category": "c", "stock": 0},
        "A": {"name": "a", "price": float("nan"), "category": "c", "stock": 1},
        "B": {"name": "b", "price": float("inf"), "category": "c", "stock": 1},
        "C": {"name": "c", "price": float("-inf"), "category": "c", "stock": 1},
        "D": {"name": "d", "price": -5, "category": "c", "stock": 1},
        "E": {"name": "e", "price": "5", "category": "c", "stock": 1},
        "F": {"name": "f", "price": 5, "category": "c", "stock": True},
        "G": {"name": "g", "price": 5, "category": "c", "stock": -1},
        "H": {"name": "h", "price": 5, "category": "c", "stock": 1.0},
    })
    assert list(inventory) == ["OK"]
    assert len(problems) == 8 and all("skipped" in p for p in problems)


# ---- 5. configuration options ---------------------------------------------------
def test_misspelled_or_unknown_options_are_rejected():
    for name in ("include_shiping", "include_shipping_", "apply_discounts", "Include_Shipping",
                 "includeShipping", "discount", "shipping", "processed_id", ""):
        inv = fresh_inventory()
        order = build_order("OP1", "Ali", [("P002", 1)], "paid")
        try:
            process_all_orders(inv, [order], **{name: True})
        except ValueError as error:
            assert repr(name) in str(error) and "valid options" in str(error)
        else:
            raise AssertionError(f"expected ValueError for option {name!r}")
        assert inv["P002"]["stock"] == 50      # nothing was processed


def test_options_accept_only_real_booleans():
    for option in ("include_shipping", "apply_discount"):
        for bad in ("False", "True", "false", "no", "", 0, 1, 0.0, None, [], [True]):
            try:
                run([build_order("OP2", "Ali", [("P002", 1)], "paid")], **{option: bad})
            except ValueError:
                continue
            raise AssertionError(f"expected ValueError for {option}={bad!r}")
    # the string "False" must not silently act as False (or as True)
    try:
        process_order(build_order("OP3", "Ali", [("P002", 1)], "paid"), fresh_inventory(), set(),
                      include_shipping="False")
    except ValueError:
        pass
    else:
        raise AssertionError("process_order accepted the string 'False'")


def test_both_options_false_and_true_are_accepted():
    order = [build_order("OP4", "Ali", [("P001", 1)], "paid")]     # 1200
    plain, _ = run(order, include_shipping=False, apply_discount=False)
    assert (plain[0]["discount"], plain[0]["shipping"], plain[0]["total"]) == (0, 0, 1200)
    full, _ = run(order, include_shipping=True, apply_discount=True)
    assert (full[0]["discount"], full[0]["shipping"], full[0]["total"]) == (180, 0, 1020)


# ---- 6. money calculations -------------------------------------------------------
def test_money_has_no_floating_point_drift():
    inv = money_inventory(0.1, 1.1, 19.99)
    orders = [build_order("MD1", "Ali", [("M1", 3)], "paid"),      # 0.1 x 3 -> 0.30000000000000004 in floats
              build_order("MD2", "Ali", [("M2", 3)], "paid"),      # 1.1 x 3 -> 3.3000000000000003 in floats
              build_order("MD3", "Ali", [("M3", 3)], "paid")]      # 19.99 x 3
    results = process_all_orders(inv, orders, include_shipping=False)
    assert [r["subtotal"] for r in results] == [0.3, 3.3, 59.97]
    assert [r["total"] for r in results] == [0.3, 3.3, 59.97]


def test_money_rounding_is_half_up():
    # 200.10 x 5% = 10.005 -> $10.01 (plain float round() would give 10.00)
    results, _ = run([build_order("MR1", "Ali", [("M1", 1)], "paid")], money_inventory(200.10))
    r = results[0]
    assert (r["subtotal"], r["discount"], r["shipping"]) == (200.10, 10.01, 20)
    assert (r["revenue"], r["total"]) == (190.09, 210.09)


def test_money_boundaries_through_full_order_processing():
    # price, expected discount, expected shipping, expected total
    cases = [(199.99, 0.00, 20, 219.99),     # below $200: no discount, shipping
             (200.00, 10.00, 20, 210.00),    # $200: 5%
             (499.99, 25.00, 20, 494.99),    # 24.9995 rounds half up to 25.00
             (500.00, 50.00, 0, 450.00),     # $500: 10% and free shipping
             (999.99, 100.00, 0, 899.99),    # 99.999 rounds to 100.00
             (1000.00, 150.00, 0, 850.00)]   # $1000: 15%
    for price, discount, shipping, total in cases:
        results, _ = run([build_order("MB", "Ali", [("M1", 1)], "paid")], money_inventory(price))
        r = results[0]
        assert (r["discount"], r["shipping"], r["total"]) == (discount, shipping, total), price


def test_money_report_totals_are_exact():
    inv = money_inventory(0.10)
    orders = [build_order(f"MT{i}", "Ali", [("M1", 1)], "paid") for i in range(10)]
    report = build_report(process_all_orders(inv, orders), inv)
    assert report["total_revenue"] == 1.0         # ten x $0.10 merchandise, exact in cents (a float sum gives 0.9999999999999999)
    assert report["total_shipping"] == 200.0 and report["total_discount"] == 0


def test_money_add_money_is_exact():
    assert add_money(*[0.1] * 10) == 1.0
    assert add_money(0.1, 0.2, 0.3) == 0.6
    assert add_money(10.005) == 10.01             # half up, not banker's rounding


def test_revenue_excludes_shipping_and_shipping_is_separate():
    results, inv = run(get_starter_orders())
    report = build_report(results, inv)
    assert report["total_revenue"] == 1490.0       # merchandise after discount only
    assert report["total_shipping"] == 20.0        # reported in its own field
    paid_totals = add_money(*[r["total"] for r in results if r["status"] == "paid"])
    assert paid_totals == 1510.0 == add_money(report["total_revenue"], report["total_shipping"])
    text = format_report(report)
    assert "Total Revenue: $1,490.00" in text and "Total Shipping: $20.00" in text
    # switching shipping off removes the shipping figure but must not change revenue
    results_free, inv_free = run(get_starter_orders(), include_shipping=False)
    report_free = build_report(results_free, inv_free)
    assert (report_free["total_revenue"], report_free["total_shipping"]) == (1490.0, 0.0)


def test_pending_and_rejected_add_nothing_to_revenue_discount_or_shipping():
    orders = [build_order("RX1", "Ali", [("P001", 1)], "pending"),     # $1200 would earn a discount
              build_order("RX2", "Ali", [("P999", 1)], "paid")]        # rejected: unknown product
    results, inv = run(orders)
    report = build_report(results, inv)
    assert [r["status"] for r in results] == ["pending", "rejected"]
    assert (report["total_revenue"], report["total_discount"], report["total_shipping"]) == (0, 0, 0)
    assert stocks(inv) == stocks(fresh_inventory())


# ---- 7. named constants keep their values -------------------------------------------
def test_named_constants_values_unchanged():
    assert ecommerce.DISCOUNT_TIERS == ((1000, 0.15), (500, 0.10), (200, 0.05))
    assert (ecommerce.FREE_SHIPPING_MIN, ecommerce.SHIPPING_FEE) == (500, 20)
    assert ecommerce.LOW_STOCK_THRESHOLD == 10


# ---- 8. customer and order ID validation ----------------------------------------------
def test_customer_must_be_non_empty_string():
    for bad in (None, "", "   ", "\t\n", 0, 5, 1.5, True, ["Ali"], {"n": "Ali"}):
        order = {"order_id": "CU1", "customer": bad, "payment_status": "paid",
                 "items": [{"product_id": "P002", "quantity": 1}]}
        results, inv = run([order])
        assert results[0]["status"] == "rejected", repr(bad)
        assert "customer" in results[0]["errors"][0] and results[0]["customer"] == "UNKNOWN"
        assert inv["P002"]["stock"] == 50


def test_order_id_must_be_non_empty_string():
    for bad in (None, "", "   ", 0, 7, 1.5, True, ["ORD1"], {"id": 1}, ("ORD1",)):
        order = {"order_id": bad, "customer": "Ali", "payment_status": "paid",
                 "items": [{"product_id": "P002", "quantity": 1}]}
        results, inv = run([order])
        assert results[0]["status"] == "rejected", repr(bad)
        assert "order_id" in results[0]["errors"][0] and results[0]["order_id"] == "UNKNOWN"
        assert inv["P002"]["stock"] == 50


# ---- 9. business rules still hold -----------------------------------------------------------
def test_rules_combined_quantities_and_ties_still_hold():
    results, inv = run([build_order("R1", "Ali", [("P004", 8), ("P004", 8)], "paid")])
    assert results[0]["status"] == "rejected" and inv["P004"]["stock"] == 15
    results, inv = run([build_order("R2", "Ali", [("P002", 2), ("P003", 2)], "paid")])
    assert build_report(results, inv)["top_products"] == ["Mouse", "Keyboard"]


# =========================================================================
# Regression tests: oversized orders and seen_ids validation
# =========================================================================
OVERSIZED_MESSAGE = "maximum supported amount"


def test_max_order_amount_constant():
    assert ecommerce.MAX_ORDER_AMOUNT == 1_000_000_000_000


def test_oversized_orders_are_rejected_without_crash_or_stock_change():
    cases = [
        ("price 1e308, qty 1", 1e308, 5, 1),
        ("price 1e308, qty 2 (used to raise OverflowError)", 1e308, 5, 2),
        ("price near the float maximum", 1.7e308, 5, 1),
        ("small price, huge stock and quantity", 25, 10 ** 310, 10 ** 309),
        ("tiny price, enormous quantity", 0.01, 10 ** 400, 10 ** 400),
    ]
    for label, price, stock, quantity in cases:
        inventory, problems = prepare_inventory(
            {"H": {"name": "Huge", "price": price, "category": "Test", "stock": stock}})
        assert problems == [], label
        before = stocks(inventory)
        processed = set()
        results = process_all_orders(inventory, [build_order("BIG", "Ali", [("H", quantity)], "paid")], processed)
        assert results[0]["status"] == "rejected", label
        assert OVERSIZED_MESSAGE in results[0]["errors"][0], label
        assert results[0]["total"] == 0 and results[0]["units"] == {}, label
        assert stocks(inventory) == before, label          # no stock change
        assert processed == set(), label                   # ID not remembered


def test_oversized_order_does_not_stop_the_batch():
    inv = money_inventory(25, 1e308)                       # M1 = $25, M2 = $1e308
    processed = set()
    orders = [build_order("A", "Ali", [("M1", 2)], "paid"),
              build_order("B", "Ali", [("M2", 2)], "paid"),       # oversized, paid
              build_order("C", "Ali", [("M1", 1)], "paid"),
              build_order("D", "Ali", [("M2", 1)], "pending"),    # oversized, pending
              build_order("E", "Ali", [("M1", 3)], "paid")]
    results = process_all_orders(inv, orders, processed)
    assert [r["status"] for r in results] == ["paid", "rejected", "paid", "rejected", "paid"]
    assert inv["M1"]["stock"] == 100 - 2 - 1 - 3 and inv["M2"]["stock"] == 100
    assert processed == {"A", "C", "E"}
    report = build_report(results, inv)                    # the report must still work
    assert (report["paid_orders"], report["rejected_orders"]) == (3, 2)
    assert (report["total_revenue"], report["total_shipping"]) == (150.0, 60.0)


def test_oversized_order_cannot_partially_change_inventory():
    inv = money_inventory(25, 1e308)
    before = stocks(inv)
    # the valid M1 line must not be deducted when another line makes the order oversized
    results, _ = run([build_order("PART", "Ali", [("M1", 5), ("M2", 2)], "paid")], inv)
    assert results[0]["status"] == "rejected" and OVERSIZED_MESSAGE in results[0]["errors"][0]
    assert stocks(inv) == before
    # a valid order afterwards still works on the same inventory
    results, _ = run([build_order("OK", "Ali", [("M1", 5)], "paid")], inv)
    assert results[0]["status"] == "paid" and inv["M1"]["stock"] == 95


def test_max_order_amount_boundary():
    cap = 1_000_000_000_000
    results, _ = run([build_order("AT", "Ali", [("M1", 1)], "paid")], money_inventory(cap))
    r = results[0]                                         # exactly at the limit: accepted
    assert r["status"] == "paid"
    assert (r["subtotal"], r["discount"], r["shipping"], r["total"]) == (cap, 150_000_000_000, 0, 850_000_000_000)
    results, _ = run([build_order("OVER", "Ali", [("M1", 1)], "paid")], money_inventory(1_000_000_000_000.01))
    assert results[0]["status"] == "rejected" and OVERSIZED_MESSAGE in results[0]["errors"][0]
    half = money_inventory(500_000_000_000)                # the limit reached through quantity
    assert run([build_order("Q2", "Ali", [("M1", 2)], "paid")], half)[0][0]["status"] == "paid"
    over = run([build_order("Q3", "Ali", [("M1", 3)], "paid")], half)
    assert over[0][0]["status"] == "rejected" and half["M1"]["stock"] == 98


def test_report_works_with_orders_at_the_limit():
    inv = money_inventory(1_000_000_000_000)
    orders = [build_order(f"CAP{i}", "Ali", [("M1", 1)], "paid") for i in range(3)]
    report = build_report(process_all_orders(inv, orders), inv)
    assert report["total_revenue"] == 2_550_000_000_000.0
    assert (report["total_discount"], report["total_shipping"]) == (450_000_000_000.0, 0.0)


def test_invalid_seen_ids_rejected_before_inventory_changes():
    invalid_values = [[], (), {}, "", "S1", frozenset(), None, 5, 1.5, True, b"S1"]
    for bad in invalid_values:
        for status in ("paid", "pending"):
            inv = fresh_inventory()
            before, bad_before = stocks(inv), repr(bad)
            order = build_order("S1", "Ali", [("P002", 2)], status)
            try:
                process_order(order, inv, bad)
            except ValueError as error:
                assert "seen_ids must be a set" in str(error), repr(bad)
            else:
                raise AssertionError(f"expected ValueError for seen_ids={bad!r} ({status})")
            assert stocks(inv) == before, (bad, status)    # inventory untouched
            assert repr(bad) == bad_before                 # the bad object was not modified


def test_invalid_seen_ids_is_checked_before_anything_else():
    inv = fresh_inventory()
    before = stocks(inv)
    for order in (None, 42, {}, build_order("S2", "Ali", [("P002", 1)], "paid")):
        try:
            process_order(order, inv, [], include_shipping="nope")   # bad options too
        except ValueError as error:
            assert "seen_ids" in str(error)                # seen_ids is reported first
        else:
            raise AssertionError("expected ValueError")
    assert stocks(inv) == before


def test_a_real_set_still_works_in_process_order():
    inv = fresh_inventory()
    seen = set()
    result = process_order(build_order("S3", "Ali", [("P002", 2)], "paid"), inv, seen)
    assert result["status"] == "paid" and seen == {"S3"} and inv["P002"]["stock"] == 48
    again = process_order(build_order("S3", "Ali", [("P002", 2)], "paid"), inv, seen)
    assert again["status"] == "rejected" and inv["P002"]["stock"] == 48


# ------------------------------------------------------------------- runner
def run_all_tests():
    tests = [(name, func) for name, func in sorted(globals().items())
             if name.startswith("test_") and callable(func)]
    failed = 0
    for name, func in tests:
        try:
            func()
            print(f"PASS  {name}")
        except Exception as error:  # report every failure instead of stopping
            failed += 1
            print(f"FAIL  {name}: {type(error).__name__}: {error}")
    print(f"\n{len(tests) - failed}/{len(tests)} tests passed")
    return failed


if __name__ == "__main__":
    raise SystemExit(run_all_tests())