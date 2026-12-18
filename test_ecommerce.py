"""Tests for ecommerce.py. Run with:  python test_ecommerce.py"""

import ast
import inspect
import json
import os
import tempfile
import typing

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


# =========================================================================
# Stock reservation for pending orders
# (reserve on pending, deduct on payment, release on cancel / expiry)
# =========================================================================
confirm_payment = ecommerce.confirm_payment
cancel_pending_order = ecommerce.cancel_pending_order
expire_pending_order = ecommerce.expire_pending_order


def reservation_setup(stock=10):
    """Inventory with one product M1 ($10, given stock), the processed-ID set and the reservations dict."""
    return money_inventory(10, stock=stock), set(), {}


def m1_order(order_id, quantity, status, customer="Ali"):
    return build_order(order_id, customer, [("M1", quantity)], status)


def submit(order, inv, done, res, **options):
    return process_order(order, inv, done, res, **options)


def test_pending_order_reserves_stock_without_deducting_it():
    inv, done, res = reservation_setup()
    result = submit(m1_order("A", 6, "pending"), inv, done, res)
    assert result["status"] == "pending" and result["total"] == 0
    assert inv["M1"]["stock"] == 10                         # real stock untouched
    assert res == {"A": {"customer": "Ali", "units": {"M1": 6},
                         "items": [{"product_id": "M1", "quantity": 6}]}}
    assert done == set()                                    # pending is not "processed"


def test_pending_orders_cannot_reserve_more_than_available():
    inv, done, res = reservation_setup()
    assert submit(m1_order("A", 6, "pending"), inv, done, res)["status"] == "pending"
    second = submit(m1_order("B", 6, "pending"), inv, done, res)
    assert second["status"] == "rejected"
    assert "Insufficient stock" in second["errors"][0] and "6 reserved by pending orders" in second["errors"][0]
    assert set(res) == {"A"}
    assert submit(m1_order("C", 4, "pending"), inv, done, res)["status"] == "pending"   # exactly the rest
    assert submit(m1_order("D", 1, "pending"), inv, done, res)["status"] == "rejected"  # nothing left
    assert set(res) == {"A", "C"} and inv["M1"]["stock"] == 10


def test_paid_order_cannot_use_reserved_stock():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    assert submit(m1_order("B", 5, "paid"), inv, done, res)["status"] == "rejected"   # only 4 are free
    assert submit(m1_order("B", 4, "paid"), inv, done, res)["status"] == "paid"
    assert inv["M1"]["stock"] == 6
    assert submit(m1_order("C", 1, "paid"), inv, done, res)["status"] == "rejected"   # the last 6 are reserved
    assert inv["M1"]["stock"] == 6 and set(res) == {"A"}


def test_teachers_overselling_scenario_is_prevented():
    inv, done, res = reservation_setup()                   # 10 in stock
    assert submit(m1_order("A", 6, "pending"), inv, done, res)["status"] == "pending"
    assert submit(m1_order("B", 6, "pending"), inv, done, res)["status"] == "rejected"
    assert confirm_payment("A", inv, done, res)["status"] == "paid"
    assert confirm_payment("B", inv, done, res)["status"] == "rejected"      # B never reserved anything
    assert submit(m1_order("B", 6, "paid"), inv, done, res)["status"] == "rejected"
    assert inv["M1"]["stock"] == 4                          # never negative
    assert done == {"A"}


def test_confirm_payment_deducts_reserved_stock_exactly_once():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    result = confirm_payment("A", inv, done, res)
    assert result["status"] == "paid" and result["errors"] == []
    assert (result["subtotal"], result["discount"], result["shipping"], result["total"]) == (60, 0, 20, 80)
    assert result["units"] == {"M1": 6} and result["items"] == [{"product_id": "M1", "quantity": 6}]
    assert inv["M1"]["stock"] == 4 and res == {} and done == {"A"}
    again = confirm_payment("A", inv, done, res)            # the same payment twice
    assert again["status"] == "rejected" and "Duplicate" in again["errors"][0]
    assert inv["M1"]["stock"] == 4 and done == {"A"}


def test_confirm_payment_respects_options():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    result = confirm_payment("A", inv, done, res, include_shipping=False, apply_discount=False)
    assert (result["shipping"], result["discount"], result["total"]) == (0, 0, 60)


def test_confirm_payment_with_invalid_options_changes_nothing():
    for bad in ({"include_shipping": "False"}, {"apply_discount": 1}, {"colour": True}):
        inv, done, res = reservation_setup()
        submit(m1_order("A", 6, "pending"), inv, done, res)
        try:
            confirm_payment("A", inv, done, res, **bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected ValueError for {bad}")
        assert inv["M1"]["stock"] == 10 and set(res) == {"A"} and done == set()


def test_paying_by_resubmitting_the_same_id_uses_up_the_reservation():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    assert submit(m1_order("A", 6, "paid"), inv, done, res)["status"] == "paid"
    assert inv["M1"]["stock"] == 4 and res == {}            # reservation consumed, not counted twice
    assert submit(m1_order("B", 4, "paid"), inv, done, res)["status"] == "paid"
    assert inv["M1"]["stock"] == 0
    assert submit(m1_order("A", 6, "paid"), inv, done, res)["status"] == "rejected"   # duplicate paid ID


def test_an_order_is_not_blocked_by_its_own_reservation():
    inv, done, res = reservation_setup()
    assert submit(m1_order("A", 10, "pending"), inv, done, res)["status"] == "pending"   # reserves everything
    assert submit(m1_order("A", 10, "paid"), inv, done, res)["status"] == "paid"
    assert inv["M1"]["stock"] == 0 and res == {}


def test_cancel_releases_the_reservation():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    assert submit(m1_order("B", 6, "pending"), inv, done, res)["status"] == "rejected"
    cancelled = cancel_pending_order("A", res)
    assert cancelled["status"] == "cancelled" and cancelled["units"] == {"M1": 6}
    assert cancelled["customer"] == "Ali" and cancelled["errors"] == []
    assert res == {} and inv["M1"]["stock"] == 10
    assert submit(m1_order("B", 6, "pending"), inv, done, res)["status"] == "pending"   # stock is free again
    again = cancel_pending_order("A", res)                   # cancelling twice
    assert again["status"] == "unchanged" and "No active reservation" in again["errors"][0]
    assert set(res) == {"B"} and inv["M1"]["stock"] == 10    # B's reservation was not touched


def test_expire_releases_the_reservation_and_payment_is_then_refused():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    expired = expire_pending_order("A", res)
    assert expired["status"] == "expired" and expired["units"] == {"M1": 6}
    assert res == {} and inv["M1"]["stock"] == 10
    late = confirm_payment("A", inv, done, res)              # payment arrives after expiry
    assert late["status"] == "rejected" and "No active reservation" in late["errors"][0]
    assert inv["M1"]["stock"] == 10 and done == set()
    assert expire_pending_order("A", res)["status"] == "unchanged"                  # expiring twice
    assert submit(m1_order("A", 2, "pending"), inv, done, res)["status"] == "pending"   # the ID may be ordered again


def test_cancel_and_expire_after_payment_change_nothing():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    confirm_payment("A", inv, done, res)
    for release in (cancel_pending_order, expire_pending_order):
        result = release("A", res)
        assert result["status"] == "unchanged" and result["errors"]
    assert inv["M1"]["stock"] == 4 and done == {"A"} and res == {}


def test_cancel_and_expire_release_only_their_own_reservation():
    inv, done, res = reservation_setup()
    for order_id in ("A", "B", "C"):
        submit(m1_order(order_id, 3, "pending"), inv, done, res)
    assert cancel_pending_order("B", res)["status"] == "cancelled" and set(res) == {"A", "C"}
    assert expire_pending_order("A", res)["status"] == "expired" and set(res) == {"C"}
    assert confirm_payment("C", inv, done, res)["status"] == "paid"
    assert inv["M1"]["stock"] == 7 and res == {} and done == {"C"}


def test_cancel_and_expire_never_change_the_inventory():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 3, "pending"), inv, done, res)
    submit(m1_order("B", 3, "pending"), inv, done, res)
    snapshot = repr(inv)
    cancel_pending_order("A", res)
    expire_pending_order("B", res)
    cancel_pending_order("A", res)                           # repeated / unknown ids as well
    expire_pending_order("NOPE", res)
    assert repr(inv) == snapshot


def test_confirm_payment_fails_safely_if_the_stock_is_no_longer_there():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    inv["M1"]["stock"] = 3                                   # stock lost outside the order flow
    result = confirm_payment("A", inv, done, res)
    assert result["status"] == "rejected" and "Insufficient stock" in result["errors"][0]
    assert inv["M1"]["stock"] == 3 and set(res) == {"A"} and done == set()   # nothing changed
    assert cancel_pending_order("A", res)["status"] == "cancelled"           # still cancellable


def test_confirm_payment_still_respects_other_pending_reservations():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 4, "pending"), inv, done, res)
    submit(m1_order("B", 4, "pending"), inv, done, res)
    inv["M1"]["stock"] = 7                                   # only 3 are free for A after B's 4
    assert confirm_payment("A", inv, done, res)["status"] == "rejected"
    assert inv["M1"]["stock"] == 7 and set(res) == {"A", "B"}


def test_lifecycle_functions_handle_invalid_order_ids_safely():
    for bad in (None, "", "   ", 5, 1.5, True, ["A"], {"a": 1}, ("A",), "UNKNOWN-ID"):
        inv, done, res = reservation_setup()
        submit(m1_order("A", 3, "pending"), inv, done, res)
        snapshot = (repr(inv), repr(res), repr(done))
        confirmed = confirm_payment(bad, inv, done, res)
        assert confirmed["status"] == "rejected" and confirmed["errors"], repr(bad)
        for release in (cancel_pending_order, expire_pending_order):
            released = release(bad, res)
            assert released["status"] == "unchanged" and released["errors"], repr(bad)
        assert (repr(inv), repr(res), repr(done)) == snapshot, repr(bad)


def test_lifecycle_functions_validate_their_arguments():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 3, "pending"), inv, done, res)
    for bad in ([], None, "x", 5, set(), ()):
        for call in (lambda: confirm_payment("A", inv, done, bad),
                     lambda: cancel_pending_order("A", bad),
                     lambda: expire_pending_order("A", bad)):
            try:
                call()
            except ValueError:
                continue
            raise AssertionError(f"expected ValueError for reservations={bad!r}")
    for bad in ([], None, {}, "x", frozenset()):
        try:
            confirm_payment("A", inv, bad, res)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for seen_ids={bad!r}")
    for bad in (None, [], "x"):
        try:
            confirm_payment("A", bad, done, res)
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for inventory={bad!r}")
    assert inv["M1"]["stock"] == 10 and set(res) == {"A"} and done == set()


def test_invalid_reservations_argument_is_rejected_before_stock_changes():
    for bad in ([], "x", 5, set(), ()):
        inv, done, _ = reservation_setup()
        for status in ("paid", "pending"):
            try:
                process_order(m1_order("A", 2, status), inv, done, bad)
            except ValueError as error:
                assert "reservations must be a dictionary" in str(error)
            else:
                raise AssertionError(f"expected ValueError for reservations={bad!r}")
        try:
            process_all_orders(inv, [m1_order("A", 2, "paid")], done, bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"process_all_orders accepted reservations={bad!r}")
        assert inv["M1"]["stock"] == 10 and done == set()


def test_second_pending_order_with_the_same_id_is_rejected():
    inv, done, res = reservation_setup()
    assert submit(m1_order("A", 2, "pending"), inv, done, res)["status"] == "pending"
    again = submit(m1_order("A", 5, "pending"), inv, done, res)
    assert again["status"] == "rejected" and "already has stock reserved" in again["errors"][0]
    assert res["A"]["units"] == {"M1": 2}                    # still the first reservation, not replaced
    assert submit(m1_order("B", 8, "pending"), inv, done, res)["status"] == "pending"
    assert submit(m1_order("C", 1, "pending"), inv, done, res)["status"] == "rejected"


def test_reservations_are_shared_across_calls_when_the_same_dict_is_passed():
    inv, done, res = reservation_setup()
    first = process_all_orders(inv, [m1_order("A", 6, "pending")], done, res)
    second = process_all_orders(inv, [m1_order("B", 6, "pending")], done, res)
    assert [first[0]["status"], second[0]["status"]] == ["pending", "rejected"]
    # without a shared dictionary every call starts with no reservations (the old behaviour)
    third = process_all_orders(inv, [m1_order("B", 6, "pending")], done)
    assert third[0]["status"] == "pending" and set(res) == {"A"}


def test_reservation_is_independent_of_later_changes_to_the_input_order():
    inv, done, res = reservation_setup()
    order = m1_order("A", 6, "pending")
    submit(order, inv, done, res)
    order["items"][0]["quantity"] = 1                        # change the caller's order afterwards
    order["items"].append({"product_id": "M1", "quantity": 99})
    order["payment_status"] = "paid"
    result = confirm_payment("A", inv, done, res)
    assert result["status"] == "paid" and inv["M1"]["stock"] == 4
    assert result["items"] == [{"product_id": "M1", "quantity": 6}]


def test_rejected_and_malformed_orders_reserve_nothing():
    inv = money_inventory(10, 1e308, stock=10)
    done, res = set(), {}
    orders = [None, 42, "ORD", {}, m1_order("B1", 2, "refunded"), m1_order("B2", 0, "pending"),
              m1_order("B3", 11, "pending"), build_order("B4", "Ali", [], "pending"),
              build_order("B5", "Ali", [("M2", 1)], "pending"),      # oversized
              build_order("B6", "Ali", [("NOPE", 1)], "pending"),
              build_order("B7", "", [("M1", 1)], "pending"),
              m1_order("OK", 2, "pending")]
    results = process_all_orders(inv, orders, done, res)
    assert [r["status"] for r in results] == ["rejected"] * 11 + ["pending"]
    assert set(res) == {"OK"} and res["OK"]["units"] == {"M1": 2}
    assert inv["M1"]["stock"] == 10 and inv["M2"]["stock"] == 10


def test_full_reservation_lifecycle_in_one_scenario():
    inv, done, res = reservation_setup()                     # stock 10
    batch = [m1_order("A", 4, "pending"), m1_order("B", 4, "pending"),
             m1_order("C", 3, "paid"),                       # only 2 are free -> rejected
             m1_order("C2", 2, "paid"),                      # exactly the 2 free ones
             m1_order("D", 1, "pending")]                    # nothing free any more -> rejected
    results = process_all_orders(inv, batch, done, res)
    assert [r["status"] for r in results] == ["pending", "pending", "rejected", "paid", "rejected"]
    assert inv["M1"]["stock"] == 8 and set(res) == {"A", "B"}
    assert confirm_payment("A", inv, done, res)["status"] == "paid" and inv["M1"]["stock"] == 4
    assert cancel_pending_order("B", res)["status"] == "cancelled" and res == {}
    assert submit(m1_order("E", 4, "paid"), inv, done, res)["status"] == "paid"
    assert inv["M1"]["stock"] == 0 and done == {"A", "C2", "E"}


def test_starter_data_pending_order_reserves_five_mice():
    inv = fresh_inventory()
    done, res = set(), {}
    results = process_all_orders(inv, get_starter_orders(), done, res)
    assert [r["status"] for r in results] == ["paid", "paid", "pending"]
    assert stocks(inv) == {"P001": 9, "P002": 48, "P003": 18, "P004": 14}     # unchanged by the reservation
    assert set(res) == {"ORD003"} and res["ORD003"]["units"] == {"P002": 5}
    paid = confirm_payment("ORD003", inv, done, res)         # 5 x $25 = $125, no discount, $20 shipping
    assert (paid["status"], paid["subtotal"], paid["revenue"], paid["shipping"], paid["total"]) == ("paid", 125, 125, 20, 145)
    assert inv["P002"]["stock"] == 43 and res == {} and done == {"ORD001", "ORD002", "ORD003"}


# ---- paying a reserved order: it must match the original reservation -------------
def two_product_setup():
    """Products M1 ($10) and M2 ($20), stock 10 each, plus an empty processed-ID set and reservations dict."""
    return money_inventory(10, 20, stock=10), set(), {}


def assert_nothing_changed(inv, done, res, snapshot):
    assert (repr(inv), repr(res), repr(done)) == snapshot


def test_paid_resubmission_with_a_different_customer_is_rejected():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending", customer="Ali"), inv, done, res)
    snapshot = (repr(inv), repr(res), repr(done))
    for other in ("Bob", "ali", "Ali ", "ALI"):               # any difference, even case or spacing
        result = submit(m1_order("A", 6, "paid", customer=other), inv, done, res)
        assert result["status"] == "rejected", other
        assert "does not match its pending reservation" in result["errors"][0] and "customer" in result["errors"][0]
        assert_nothing_changed(inv, done, res, snapshot)
    # the original order can still be paid, once
    ok = submit(m1_order("A", 6, "paid", customer="Ali"), inv, done, res)
    assert ok["status"] == "paid" and inv["M1"]["stock"] == 4 and res == {} and done == {"A"}


def test_paid_resubmission_with_a_different_quantity_is_rejected():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    snapshot = (repr(inv), repr(res), repr(done))
    for quantity in (5, 7, 1, 10):                             # smaller and larger (7 and 10 would fit in stock)
        result = submit(m1_order("A", quantity, "paid"), inv, done, res)
        assert result["status"] == "rejected", quantity
        assert "does not match its pending reservation" in result["errors"][0], quantity
        assert_nothing_changed(inv, done, res, snapshot)
    ok = submit(m1_order("A", 6, "paid"), inv, done, res)
    assert ok["status"] == "paid" and inv["M1"]["stock"] == 4 and res == {} and done == {"A"}


def test_the_example_from_the_review_ali_6_units_then_bob_5_units():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending", customer="Ali"), inv, done, res)
    snapshot = (repr(inv), repr(res), repr(done))
    result = submit(m1_order("A", 5, "paid", customer="Bob"), inv, done, res)
    assert result["status"] == "rejected" and len(result["errors"]) == 2     # customer AND quantity
    assert_nothing_changed(inv, done, res, snapshot)
    assert res["A"]["customer"] == "Ali" and res["A"]["units"] == {"M1": 6}
    assert submit(m1_order("A", 6, "paid", customer="Ali"), inv, done, res)["status"] == "paid"


def test_paid_resubmission_with_different_product_ids_is_rejected():
    for label, items in (("other product", [("M2", 6)]),
                         ("extra product", [("M1", 6), ("M2", 1)]),
                         ("swapped product", [("M2", 6), ("M1", 0)])):
        inv, done, res = two_product_setup()
        submit(m1_order("A", 6, "pending"), inv, done, res)
        snapshot = (repr(inv), repr(res), repr(done))
        result = submit(build_order("A", "Ali", items, "paid"), inv, done, res)
        assert result["status"] == "rejected", label
        assert result["errors"], label
        assert_nothing_changed(inv, done, res, snapshot)
        ok = submit(m1_order("A", 6, "paid"), inv, done, res)
        assert ok["status"] == "paid" and inv["M1"]["stock"] == 4 and inv["M2"]["stock"] == 10, label


def test_paid_resubmission_missing_a_reserved_product_is_rejected():
    inv, done, res = two_product_setup()
    pending = build_order("A", "Ali", [("M1", 2), ("M2", 3)], "pending")
    submit(pending, inv, done, res)
    snapshot = (repr(inv), repr(res), repr(done))
    for items in ([("M1", 2)], [("M2", 3)], [("M1", 2), ("M2", 2)], [("M1", 3), ("M2", 3)]):
        result = submit(build_order("A", "Ali", items, "paid"), inv, done, res)
        assert result["status"] == "rejected", items
        assert_nothing_changed(inv, done, res, snapshot)
    ok = submit(build_order("A", "Ali", [("M1", 2), ("M2", 3)], "paid"), inv, done, res)
    assert ok["status"] == "paid" and (inv["M1"]["stock"], inv["M2"]["stock"]) == (8, 7) and res == {}


def test_matching_resubmission_may_list_the_items_differently():
    inv, done, res = two_product_setup()
    submit(build_order("A", "Ali", [("M1", 2), ("M2", 3)], "pending"), inv, done, res)
    # same products and total quantities, other line order and split lines
    reordered = build_order("A", "Ali", [("M2", 1), ("M1", 2), ("M2", 2)], "paid")
    assert submit(reordered, inv, done, res)["status"] == "paid"
    assert (inv["M1"]["stock"], inv["M2"]["stock"]) == (8, 7) and res == {} and done == {"A"}


def test_mismatched_payment_in_a_batch_does_not_stop_later_orders():
    inv, done, res = reservation_setup()
    batch = [m1_order("A", 6, "pending", customer="Ali"),
             m1_order("A", 5, "paid", customer="Bob"),            # mismatch -> rejected
             m1_order("B", 4, "paid", customer="Cy"),             # unrelated, fits in the free stock
             m1_order("A", 6, "paid", customer="Ali")]            # the real payment
    results = process_all_orders(inv, batch, done, res)
    assert [r["status"] for r in results] == ["pending", "rejected", "paid", "paid"]
    assert inv["M1"]["stock"] == 0 and res == {} and done == {"A", "B"}


def test_mismatched_payment_leaves_the_reservation_cancellable_and_blocking_stock():
    inv, done, res = reservation_setup()
    submit(m1_order("A", 6, "pending"), inv, done, res)
    submit(m1_order("A", 5, "paid", customer="Bob"), inv, done, res)
    assert submit(m1_order("B", 5, "paid"), inv, done, res)["status"] == "rejected"   # A's 6 are still reserved
    assert cancel_pending_order("A", res)["status"] == "cancelled"
    assert submit(m1_order("B", 5, "paid"), inv, done, res)["status"] == "paid"


def test_new_orders_and_confirm_payment_are_not_affected_by_the_match_check():
    inv, done, res = reservation_setup()
    # an ID without a reservation can be paid with any customer / quantity
    assert submit(m1_order("X", 3, "paid", customer="Zoe"), inv, done, res)["status"] == "paid"
    # a pending order is compared with nothing (a second pending with the same ID is still refused)
    assert submit(m1_order("A", 2, "pending"), inv, done, res)["status"] == "pending"
    assert submit(m1_order("A", 9, "pending", customer="Bob"), inv, done, res)["status"] == "rejected"
    # confirm_payment always uses the reservation itself
    paid = confirm_payment("A", inv, done, res)
    assert paid["status"] == "paid" and paid["customer"] == "Ali" and paid["units"] == {"M1": 2}


# =========================================================================
# JSON persistent storage for processed (paid) order IDs
# Every test below works in its own temporary folder, so no test shares a file
# with another test or with the real project.
# =========================================================================
STORE_NAME = "processed_ids.json"
load_processed_ids = ecommerce.load_processed_ids
save_processed_ids = ecommerce.save_processed_ids


def store_content(path):
    with open(path, encoding="utf-8") as file:
        return json.load(file)


def file_text(path):
    with open(path, "rb") as file:
        return file.read()


def write_store_text(path, text):
    with open(path, "w", encoding="utf-8") as file:
        file.write(text)


def new_session(stock=100):
    """A brand-new program run: fresh inventory, empty processed-ID set, no reservations."""
    return money_inventory(10, stock=stock), set(), {}


def test_json_paid_order_id_is_written_to_json():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = new_session()
        results = process_all_orders(inv, [m1_order("A", 2, "paid")], done, res, storage_path=path)
        assert results[0]["status"] == "paid"
        assert store_content(path) == {"processed_order_ids": ["A"]}
        assert os.listdir(folder) == [STORE_NAME]            # no temporary files left behind
        assert done == {"A"} and inv["M1"]["stock"] == 98


def test_json_ids_are_saved_sorted_and_without_duplicates():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = new_session()
        orders = [m1_order("B", 1, "paid"), m1_order("A", 1, "paid"), m1_order("B", 1, "paid")]
        results = process_all_orders(inv, orders, done, res, storage_path=path)
        assert [r["status"] for r in results] == ["paid", "paid", "rejected"]
        assert store_content(path) == {"processed_order_ids": ["A", "B"]}


def test_json_a_new_session_loads_the_saved_ids():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv1, done1, res1 = new_session()
        process_all_orders(inv1, [m1_order("A", 2, "paid"), m1_order("B", 3, "paid")], done1, res1, storage_path=path)
        inv2, done2, res2 = new_session()                    # the program is started again
        assert done2 == set()
        process_all_orders(inv2, [], done2, res2, storage_path=path)
        assert done2 == {"A", "B"}                           # loaded even though no order was processed
        assert load_processed_ids(path) == {"A", "B"}


def test_json_a_previously_processed_id_is_rejected_after_reloading():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv1, done1, res1 = new_session()
        process_all_orders(inv1, [m1_order("A", 2, "paid")], done1, res1, storage_path=path)
        inv2, done2, res2 = new_session()                    # new session, new empty set
        results = process_all_orders(inv2, [m1_order("A", 2, "paid"), m1_order("C", 1, "paid")],
                                     done2, res2, storage_path=path)
        assert [r["status"] for r in results] == ["rejected", "paid"]
        assert "Duplicate order ID A" in results[0]["errors"][0]
        assert inv2["M1"]["stock"] == 99                     # the duplicate did not touch stock
        assert store_content(path) == {"processed_order_ids": ["A", "C"]}


def test_json_reloaded_ids_are_rejected_by_process_order_and_confirm_payment_too():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv1, done1, res1 = new_session()
        process_order(m1_order("A", 2, "paid"), inv1, done1, res1, storage_path=path)
        inv2, done2, res2 = new_session()
        for status in ("paid", "pending"):                   # an ID paid earlier cannot come back as anything
            result = process_order(m1_order("A", 2, status), inv2, done2, res2, storage_path=path)
            assert result["status"] == "rejected" and "Duplicate" in result["errors"][0]
        assert done2 == {"A"} and res2 == {} and inv2["M1"]["stock"] == 100
        late = confirm_payment("A", inv2, done2, res2, storage_path=path)
        assert late["status"] == "rejected" and "Duplicate" in late["errors"][0]
        assert inv2["M1"]["stock"] == 100


def test_json_pending_orders_are_not_persisted():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = new_session()
        result = process_order(m1_order("A", 2, "pending"), inv, done, res, storage_path=path)
        assert result["status"] == "pending" and set(res) == {"A"}
        assert os.listdir(folder) == []                      # nothing was written at all
        write_store_text(path, '{"processed_order_ids": ["X"]}')
        before = file_text(path)
        process_order(m1_order("B", 2, "pending"), inv, done, res, storage_path=path)
        assert file_text(path) == before and done == {"X"}   # file untouched, pending ID not "processed"


def test_json_rejected_and_malformed_orders_are_not_persisted():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = money_inventory(10, 1e308, stock=100), set(), {}
        bad_orders = [None, 42, "ORD", {}, m1_order("B1", 2, "refunded"), m1_order("B2", 0, "paid"),
                      m1_order("B3", 101, "paid"), build_order("B4", "Ali", [], "paid"),
                      build_order("B5", "Ali", [("M2", 1)], "paid"),          # oversized
                      build_order("B6", "Ali", [("NOPE", 1)], "paid"),
                      build_order("B7", "", [("M1", 1)], "paid")]
        results = process_all_orders(inv, bad_orders, done, res, storage_path=path)
        assert [r["status"] for r in results] == ["rejected"] * len(bad_orders)
        assert os.listdir(folder) == [] and done == set()
        ok = process_all_orders(inv, [m1_order("OK", 1, "paid")] + bad_orders[:3], done, res, storage_path=path)
        assert [r["status"] for r in ok] == ["paid", "rejected", "rejected", "rejected"]
        assert store_content(path) == {"processed_order_ids": ["OK"]}


def test_json_confirmed_payments_are_persisted():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = new_session()
        process_order(m1_order("A", 6, "pending"), inv, done, res, storage_path=path)
        assert os.listdir(folder) == []                      # still pending: nothing saved
        paid = confirm_payment("A", inv, done, res, storage_path=path)
        assert paid["status"] == "paid" and inv["M1"]["stock"] == 94 and res == {}
        assert store_content(path) == {"processed_order_ids": ["A"]}
        inv2, done2, res2 = new_session()                    # next session
        assert confirm_payment("A", inv2, done2, res2, storage_path=path)["status"] == "rejected"
        assert process_order(m1_order("A", 6, "paid"), inv2, done2, res2, storage_path=path)["status"] == "rejected"
        assert inv2["M1"]["stock"] == 100


def test_json_paying_a_reserved_order_by_resubmitting_it_is_persisted():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = new_session()
        process_order(m1_order("A", 6, "pending"), inv, done, res, storage_path=path)
        result = process_order(m1_order("A", 6, "paid"), inv, done, res, storage_path=path)
        assert result["status"] == "paid" and res == {} and inv["M1"]["stock"] == 94
        assert store_content(path) == {"processed_order_ids": ["A"]}


def test_json_failed_payment_confirmation_does_not_persist_the_id():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = new_session()
        # 1. nothing was reserved for this ID
        assert confirm_payment("NOPE", inv, done, res, storage_path=path)["status"] == "rejected"
        # 2. the reserved stock disappeared before the payment arrived
        process_order(m1_order("A", 6, "pending"), inv, done, res, storage_path=path)
        inv["M1"]["stock"] = 3
        assert confirm_payment("A", inv, done, res, storage_path=path)["status"] == "rejected"
        # 3. a "paid" resubmission that does not match the reservation
        bad = process_order(m1_order("A", 6, "paid", customer="Bob"), inv, done, res, storage_path=path)
        assert bad["status"] == "rejected"
        # 4. invalid options
        try:
            confirm_payment("A", inv, done, res, storage_path=path, include_shipping="no")
        except ValueError:
            pass
        else:
            raise AssertionError("expected ValueError")
        assert os.listdir(folder) == [] and done == set()    # nothing was ever written
        assert inv["M1"]["stock"] == 3 and set(res) == {"A"}


def test_caller_supplied_processed_ids_set_still_works_without_json():
    calls = []
    real_save = ecommerce.save_processed_ids
    ecommerce.save_processed_ids = lambda *args, **kwargs: calls.append(args)    # must never be called
    try:
        inv, done, res = new_session()
        done.add("PRE")                                      # an ID the caller already knows
        results = process_all_orders(inv, [m1_order("PRE", 1, "paid"), m1_order("A", 1, "paid")], done, res)
        assert [r["status"] for r in results] == ["rejected", "paid"] and done == {"PRE", "A"}
        assert process_order(m1_order("B", 1, "paid"), inv, done, res)["status"] == "paid"
        process_order(m1_order("C", 1, "pending"), inv, done, res)
        assert confirm_payment("C", inv, done, res)["status"] == "paid"
        assert calls == []                                   # without storage_path nothing is saved
    finally:
        ecommerce.save_processed_ids = real_save


def test_caller_supplied_processed_ids_set_still_works_with_json():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        write_store_text(path, '{"processed_order_ids": ["OLD"]}')
        inv, done, res = new_session()
        done.add("PRE")                                      # known to the caller only
        results = process_all_orders(inv, [m1_order("PRE", 1, "paid"), m1_order("OLD", 1, "paid"),
                                           m1_order("A", 1, "paid")], done, res, storage_path=path)
        assert [r["status"] for r in results] == ["rejected", "rejected", "paid"]
        assert done == {"PRE", "OLD", "A"}                   # the caller's set gets the loaded IDs too
        assert store_content(path) == {"processed_order_ids": ["A", "OLD"]}   # the file keeps its own IDs


def test_json_missing_file_is_handled_safely():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        assert load_processed_ids(path) == set()
        assert os.listdir(folder) == []                      # loading never creates the file
        inv, done, res = new_session()
        assert process_order(m1_order("A", 1, "pending"), inv, done, res, storage_path=path)["status"] == "pending"
        assert process_order(m1_order("B", 1, "paid"), inv, done, res, storage_path=path)["status"] == "paid"
        assert store_content(path) == {"processed_order_ids": ["B"]}


def test_json_corrupted_file_is_never_treated_as_empty():
    corrupted = ["", "   ", "{", "not json", '{"processed_order_ids": ["A"', "\x00",
                 '{"processed_order_ids": ["A"]} extra', "[1, 2"]
    for text in corrupted:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, STORE_NAME)
            write_store_text(path, text)
            before = file_text(path)
            inv, done, res = new_session()
            for call in (lambda: load_processed_ids(path),
                         lambda: process_order(m1_order("A", 1, "paid"), inv, done, res, storage_path=path),
                         lambda: process_all_orders(inv, [], done, res, storage_path=path),
                         lambda: process_all_orders(inv, [m1_order("A", 1, "paid")], done, res, storage_path=path),
                         lambda: confirm_payment("A", inv, done, res, storage_path=path)):
                try:
                    call()
                except ValueError as error:
                    assert "not valid JSON" in str(error), text
                else:
                    raise AssertionError(f"corrupted file {text!r} was accepted")
            assert file_text(path) == before                 # never overwritten
            assert inv["M1"]["stock"] == 100 and done == set() and res == {}
            assert os.listdir(folder) == [STORE_NAME]


def test_json_unreadable_file_is_handled_safely():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        with open(path, "wb") as file:
            file.write(b"\xff\xfe\x00 not utf-8")
        for target in (path, folder):                        # undecodable bytes, and a folder instead of a file
            inv, done, res = new_session()
            try:
                process_order(m1_order("A", 1, "paid"), inv, done, res, storage_path=target)
            except ValueError as error:
                assert "Cannot read" in str(error)
            else:
                raise AssertionError(f"{target!r} was accepted")
            assert inv["M1"]["stock"] == 100 and done == set()


def test_json_invalid_stored_data_is_rejected_without_losing_ids():
    invalid = ["[]", '["A"]', "null", "5", '"A"', "true", "{}", '{"other": ["A"]}',
               '{"processed_order_ids": "A"}', '{"processed_order_ids": null}', '{"processed_order_ids": {"A": 1}}',
               '{"processed_order_ids": ["A", 5]}', '{"processed_order_ids": ["A", ""]}',
               '{"processed_order_ids": ["A", "   "]}', '{"processed_order_ids": [["A"]]}',
               '{"processed_order_ids": ["A", null]}', '{"processed_order_ids": ["A"], "extra": 1}']
    for text in invalid:
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, STORE_NAME)
            write_store_text(path, text)
            inv, done, res = new_session()
            for call in (lambda: load_processed_ids(path),
                         lambda: process_order(m1_order("B", 1, "paid"), inv, done, res, storage_path=path),
                         lambda: process_all_orders(inv, [m1_order("B", 1, "paid")], done, res, storage_path=path)):
                try:
                    call()
                except ValueError as error:
                    assert "invalid contents" in str(error), text
                else:
                    raise AssertionError(f"invalid data {text!r} was accepted")
            assert file_text(path) == text.encode() and inv["M1"]["stock"] == 100 and done == set(), text


def test_json_valid_stored_data_variants_are_accepted():
    cases = {'{"processed_order_ids": []}': set(), '{"processed_order_ids": ["A", "A", "B"]}': {"A", "B"},
             '{"processed_order_ids": ["\\u00d6rder-1"]}': {"\u00d6rder-1"}}
    for text, expected in cases.items():
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, STORE_NAME)
            write_store_text(path, text)
            assert load_processed_ids(path) == expected, text


def test_json_existing_ids_are_never_lost_when_new_ones_are_saved():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        write_store_text(path, '{"processed_order_ids": ["OLD2", "OLD1"]}')
        inv, done, res = new_session()
        process_order(m1_order("NEW", 1, "paid"), inv, done, res, storage_path=path)
        assert store_content(path) == {"processed_order_ids": ["NEW", "OLD1", "OLD2"]}
        process_order(m1_order("MORE", 1, "paid"), inv, done, res, storage_path=path)
        assert store_content(path) == {"processed_order_ids": ["MORE", "NEW", "OLD1", "OLD2"]}


def test_json_write_failure_leaves_a_consistent_state():
    with tempfile.TemporaryDirectory() as folder:
        folder_for_later = os.path.join(folder, "later")
        path = os.path.join(folder_for_later, STORE_NAME)    # this folder does not exist yet: writing fails
        inv, done, res = new_session(stock=10)
        process_order(m1_order("A", 6, "pending"), inv, done, res, storage_path=path)
        snapshot = (repr(inv), repr(res), repr(done))
        result = process_order(m1_order("A", 6, "paid"), inv, done, res, storage_path=path)
        assert result["status"] == "rejected" and result["errors"][0].startswith("Could not save processed order ID A")
        assert result["units"] == {} and result["total"] == 0
        assert (repr(inv), repr(res), repr(done)) == snapshot            # stock, reservation, processed IDs
        assert os.listdir(folder) == []
        # a whole batch fails the same way, one order at a time
        batch = process_all_orders(inv, [m1_order("X", 1, "paid"), m1_order("Y", 1, "paid")], done, res, storage_path=path)
        assert [r["status"] for r in batch] == ["rejected", "rejected"]
        assert (repr(inv), repr(res), repr(done)) == snapshot
        # once the problem is fixed the very same order can be paid, once
        os.mkdir(folder_for_later)
        retry = process_order(m1_order("A", 6, "paid"), inv, done, res, storage_path=path)
        assert retry["status"] == "paid" and inv["M1"]["stock"] == 4 and res == {} and done == {"A"}
        assert store_content(path) == {"processed_order_ids": ["A"]}


def test_json_interrupted_write_keeps_the_old_file_and_state_intact():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        write_store_text(path, '{"processed_order_ids": ["X"]}')
        before = file_text(path)
        inv, done, res = new_session()
        real_replace = os.replace

        def failing_replace(source, target):
            raise OSError("disk full")
        os.replace = failing_replace
        try:
            result = process_order(m1_order("A", 2, "paid"), inv, done, res, storage_path=path)
        finally:
            os.replace = real_replace
        assert result["status"] == "rejected" and "disk full" in result["errors"][0]
        assert file_text(path) == before                      # the old file is intact and still valid
        assert os.listdir(folder) == [STORE_NAME]             # the temporary file was cleaned up
        assert inv["M1"]["stock"] == 100 and done == {"X"} and res == {}
        assert process_order(m1_order("A", 2, "paid"), inv, done, res, storage_path=path)["status"] == "paid"
        assert store_content(path) == {"processed_order_ids": ["A", "X"]}


def test_json_write_failure_during_confirm_payment_keeps_the_order_reserved():
    with tempfile.TemporaryDirectory() as folder:
        later = os.path.join(folder, "later")
        path = os.path.join(later, STORE_NAME)
        inv, done, res = new_session(stock=10)
        process_order(m1_order("A", 6, "pending"), inv, done, res)
        snapshot = (repr(inv), repr(res), repr(done))
        result = confirm_payment("A", inv, done, res, storage_path=path)
        assert result["status"] == "rejected" and "Could not save" in result["errors"][0]
        assert (repr(inv), repr(res), repr(done)) == snapshot
        os.mkdir(later)
        assert confirm_payment("A", inv, done, res, storage_path=path)["status"] == "paid"
        assert inv["M1"]["stock"] == 4 and res == {} and store_content(path) == {"processed_order_ids": ["A"]}


def test_json_each_test_file_is_independent():
    outside = [n for n in os.listdir(".") if n.endswith(".json")]
    with tempfile.TemporaryDirectory() as folder_one, tempfile.TemporaryDirectory() as folder_two:
        path_one, path_two = os.path.join(folder_one, STORE_NAME), os.path.join(folder_two, STORE_NAME)
        assert folder_one != folder_two
        inv1, done1, res1 = new_session()
        process_order(m1_order("A", 1, "paid"), inv1, done1, res1, storage_path=path_one)
        inv2, done2, res2 = new_session()
        assert process_order(m1_order("A", 1, "paid"), inv2, done2, res2, storage_path=path_two)["status"] == "paid"
        process_order(m1_order("B", 1, "paid"), inv1, done1, res1, storage_path=path_one)
        assert store_content(path_one) == {"processed_order_ids": ["A", "B"]}
        assert store_content(path_two) == {"processed_order_ids": ["A"]}      # not affected by folder one
    assert not os.path.exists(folder_one) and not os.path.exists(folder_two)  # cleaned up afterwards
    assert [n for n in os.listdir(".") if n.endswith(".json")] == outside     # nothing leaked into the project


def test_json_storage_path_must_be_non_empty_text():
    for bad in (5, 1.5, True, [], {}, b"ids.json", "", "   "):
        inv, done, res = new_session()
        calls = (lambda: load_processed_ids(bad), lambda: save_processed_ids(bad, {"A"}),
                 lambda: process_order(m1_order("A", 1, "paid"), inv, done, res, storage_path=bad),
                 lambda: process_all_orders(inv, [], done, res, storage_path=bad),
                 lambda: confirm_payment("A", inv, done, res, storage_path=bad))
        for call in calls:
            try:
                call()
            except ValueError as error:
                assert "storage_path" in str(error), repr(bad)
            else:
                raise AssertionError(f"storage_path={bad!r} was accepted")
        assert inv["M1"]["stock"] == 100 and done == set()


def test_json_misspelled_storage_option_is_still_an_unknown_option():
    inv, done, res = new_session()
    for name in ("storage_pth", "storagepath", "processed_file"):
        try:
            process_order(m1_order("A", 1, "paid"), inv, done, res, **{name: "x.json"})
        except ValueError as error:
            assert "Unknown option" in str(error)
        else:
            raise AssertionError(name)
    assert inv["M1"]["stock"] == 100


def test_json_storage_does_not_change_results_or_reports():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        plain_inv, stored_inv = fresh_inventory(), fresh_inventory()
        plain = process_all_orders(plain_inv, get_starter_orders(), set(), {})
        stored = process_all_orders(stored_inv, get_starter_orders(), set(), {}, storage_path=path)
        assert repr(plain) == repr(stored) and stocks(plain_inv) == stocks(stored_inv)
        assert format_report(build_report(plain, plain_inv)) == format_report(build_report(stored, stored_inv))
        assert store_content(path) == {"processed_order_ids": ["ORD001", "ORD002"]}   # the pending ORD003 is not saved


# =========================================================================
# Type hints: every function is annotated, signatures are unchanged and the
# hints are only documentation (nothing is enforced at run time)
# =========================================================================
T = typing
NUMBER = T.Union[int, float]
INV = T.Dict[str, T.Dict[str, T.Any]]
ITEM = T.Dict[str, T.Any]
ORDER = T.Dict[str, T.Any]
UNITS = T.Dict[str, int]
AMOUNTS = T.Dict[str, float]
RESULT = T.Dict[str, T.Any]
RES = T.Dict[str, T.Dict[str, T.Any]]
REPORT = T.Dict[str, T.Any]
OPTIONS = T.Dict[str, bool]

# Parameters and return type of each of the 44 functions, written out by hand.
EXPECTED_ANNOTATIONS = {
    "get_starter_products": ({}, INV),
    "build_order": ({"order_id": str, "customer": str, "items": T.List[T.Tuple[str, int]], "payment_status": str}, ORDER),
    "get_starter_orders": ({}, T.List[ORDER]),
    "non_empty_text": ({"value": T.Any}, bool),
    "is_positive_int": ({"value": T.Any}, bool),
    "is_valid_price": ({"value": T.Any}, bool),
    "is_valid_stock": ({"value": T.Any}, bool),
    "validate_product": ({"product_id": T.Any, "product": T.Any}, T.List[str]),
    "prepare_inventory": ({"products": T.Any}, T.Tuple[INV, T.List[str]]),
    "normalize_status": ({"status": T.Any}, T.Optional[str]),
    "reserved_units_for": ({"reservations": RES, "exclude_order_id": T.Any}, UNITS),
    "validate_items": ({"items": T.Any, "inventory": INV, "reserved_units": T.Optional[UNITS]}, T.Tuple[T.List[str], UNITS]),
    "validate_order": ({"order": T.Any, "inventory": INV, "seen_ids": T.Set[str], "reservations": T.Optional[RES]},
                       T.Tuple[T.List[str], UNITS, T.Optional[str]]),
    "round_half_up": ({"value": __import__("decimal").Decimal}, int),
    "to_cents": ({"amount": NUMBER}, int),
    "to_dollars": ({"cents": int}, float),
    "add_money": ({"amounts": NUMBER}, float),
    "calculate_subtotal_cents": ({"units": UNITS, "inventory": INV}, int),
    "calculate_subtotal": ({"units": UNITS, "inventory": INV}, float),
    "get_discount_rate": ({"subtotal": NUMBER}, NUMBER),
    "get_shipping_cost": ({"subtotal": NUMBER}, int),
    "empty_amounts": ({}, AMOUNTS),
    "calculate_order_amounts": ({"units": UNITS, "inventory": INV, "include_shipping": bool, "apply_discount": bool}, AMOUNTS),
    "read_options": ({"options": T.Dict[str, T.Any]}, OPTIONS),
    "describe_order": ({"order": T.Any}, T.Tuple[str, str]),
    "make_result": ({"order_id": str, "customer": str, "status": str, "errors": T.List[str], "units": UNITS,
                     "amounts": AMOUNTS, "items": T.Optional[T.List[ITEM]]}, RESULT),
    "reduce_stock": ({"units": UNITS, "inventory": INV}, None),
    "reserve_stock": ({"order_id": str, "customer": str, "units": UNITS, "items": T.List[ITEM], "reservations": RES}, None),
    "release_pending_order": ({"order_id": T.Any, "reservations": RES, "new_status": str}, RESULT),
    "check_storage_path": ({"storage_path": T.Any}, str),
    "load_processed_ids": ({"storage_path": T.Any}, T.Set[str]),
    "save_processed_ids": ({"storage_path": T.Any, "order_ids": T.Iterable[str]}, None),
    "persist_paid_order": ({"order_id": str, "units": UNITS, "inventory": INV, "storage_path": T.Optional[str],
                            "stored_ids": T.Set[str]}, T.Optional[str]),
    "process_order": ({"order": T.Any, "inventory": INV, "seen_ids": T.Set[str], "reservations": T.Optional[RES],
                       "storage_path": T.Optional[str], "options": T.Any}, RESULT),
    "process_all_orders": ({"inventory": INV, "orders": T.List[T.Any], "processed_ids": T.Optional[T.Set[str]],
                            "reservations": T.Optional[RES], "storage_path": T.Optional[str], "options": T.Any}, T.List[RESULT]),
    "confirm_payment": ({"order_id": T.Any, "inventory": INV, "seen_ids": T.Set[str], "reservations": RES,
                         "storage_path": T.Optional[str], "options": T.Any}, RESULT),
    "cancel_pending_order": ({"order_id": T.Any, "reservations": RES}, RESULT),
    "expire_pending_order": ({"order_id": T.Any, "reservations": RES}, RESULT),
    "find_top": ({"totals": T.Dict[str, NUMBER]}, T.Tuple[T.List[str], NUMBER]),
    "build_report": ({"results": T.List[RESULT], "inventory": INV, "low_stock_threshold": int}, REPORT),
    "format_report": ({"report": REPORT}, str),
    "print_order_results": ({"results": T.List[RESULT]}, None),
    "print_inventory": ({"inventory": INV}, None),
    "main": ({}, None),
}

# Parameter names, order and defaults exactly as they were BEFORE the type hints were added.
EXPECTED_SIGNATURES = {
    "get_starter_products": "",
    "build_order": "order_id, customer, items, payment_status",
    "get_starter_orders": "",
    "non_empty_text": "value",
    "is_positive_int": "value",
    "is_valid_price": "value",
    "is_valid_stock": "value",
    "validate_product": "product_id, product",
    "prepare_inventory": "products",
    "normalize_status": "status",
    "reserved_units_for": "reservations, exclude_order_id=None",
    "validate_items": "items, inventory, reserved_units=None",
    "validate_order": "order, inventory, seen_ids, reservations=None",
    "round_half_up": "value",
    "to_cents": "amount",
    "to_dollars": "cents",
    "add_money": "*amounts",
    "calculate_subtotal_cents": "units, inventory",
    "calculate_subtotal": "units, inventory",
    "get_discount_rate": "subtotal",
    "get_shipping_cost": "subtotal",
    "empty_amounts": "",
    "calculate_order_amounts": "units, inventory, include_shipping=True, apply_discount=True",
    "read_options": "options",
    "describe_order": "order",
    "make_result": "order_id, customer, status, errors, units, amounts, items=None",
    "reduce_stock": "units, inventory",
    "reserve_stock": "order_id, customer, units, items, reservations",
    "release_pending_order": "order_id, reservations, new_status",
    "check_storage_path": "storage_path",
    "load_processed_ids": "storage_path",
    "save_processed_ids": "storage_path, order_ids",
    "persist_paid_order": "order_id, units, inventory, storage_path, stored_ids",
    "process_order": "order, inventory, seen_ids, reservations=None, storage_path=None, **options",
    "process_all_orders": "inventory, orders, processed_ids=None, reservations=None, storage_path=None, **options",
    "confirm_payment": "order_id, inventory, seen_ids, reservations, storage_path=None, **options",
    "cancel_pending_order": "order_id, reservations",
    "expire_pending_order": "order_id, reservations",
    "find_top": "totals",
    "build_report": "results, inventory, low_stock_threshold=10",
    "format_report": "report",
    "print_order_results": "results",
    "print_inventory": "inventory",
    "main": "",
}


def module_functions():
    return {name: value for name, value in vars(ecommerce).items()
            if inspect.isfunction(value) and value.__module__ == ecommerce.__name__}


def signature_text(function):
    parts = []
    for parameter in inspect.signature(function).parameters.values():
        prefix = "*" if parameter.kind == parameter.VAR_POSITIONAL else "**" if parameter.kind == parameter.VAR_KEYWORD else ""
        default = "" if parameter.default is parameter.empty else "=" + repr(parameter.default)
        parts.append(prefix + parameter.name + default)
    return ", ".join(parts)


def test_types_all_44_functions_are_fully_annotated():
    functions = module_functions()
    assert len(functions) == 44
    for name, function in functions.items():
        signature = inspect.signature(function)
        assert signature.return_annotation is not inspect.Signature.empty, f"{name}: no return annotation"
        for parameter in signature.parameters.values():
            assert parameter.annotation is not inspect.Parameter.empty, f"{name}({parameter.name}): not annotated"


def test_types_every_def_in_the_source_is_annotated_including_the_nested_one():
    tree = ast.parse(inspect.getsource(ecommerce))
    definitions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
    assert len(definitions) == 45 and "handle_order" in [d.name for d in definitions]   # 44 + 1 nested helper
    for node in definitions:
        assert node.returns is not None, f"{node.name}: no return annotation"
        arguments = node.args
        every_argument = arguments.posonlyargs + arguments.args + arguments.kwonlyargs if hasattr(arguments, "posonlyargs") \
            else arguments.args + arguments.kwonlyargs
        every_argument += [a for a in (arguments.vararg, arguments.kwarg) if a is not None]
        for argument in every_argument:
            assert argument.annotation is not None, f"{node.name}({argument.arg}): not annotated"


def test_types_expected_annotations_of_every_function():
    functions = module_functions()
    assert set(functions) == set(EXPECTED_ANNOTATIONS)        # also fails if a function is added or removed
    for name, (expected_parameters, expected_return) in EXPECTED_ANNOTATIONS.items():
        signature = inspect.signature(functions[name])
        actual = {p.name: p.annotation for p in signature.parameters.values()}
        assert actual == expected_parameters, f"{name}: parameter annotations differ"
        assert signature.return_annotation == expected_return, f"{name}: return annotation differs"


def test_types_annotations_resolve_with_the_typing_module():
    for name, function in module_functions().items():
        hints = T.get_type_hints(function)                     # raises if an annotation cannot be resolved
        assert "return" in hints, name
        assert set(inspect.signature(function).parameters) <= set(hints), name


def test_types_type_aliases_are_defined():
    assert ecommerce.Number == NUMBER
    assert ecommerce.Product == T.Dict[str, T.Any] and ecommerce.Item == ITEM and ecommerce.Order == ORDER
    assert ecommerce.Inventory == INV and ecommerce.Units == UNITS and ecommerce.Amounts == AMOUNTS
    assert ecommerce.Result == RESULT and ecommerce.Reservation == T.Dict[str, T.Any] and ecommerce.Reservations == RES
    assert ecommerce.Report == REPORT and ecommerce.Options == OPTIONS


def test_types_parameter_names_order_and_defaults_are_unchanged():
    functions = module_functions()
    assert set(functions) == set(EXPECTED_SIGNATURES)
    for name, expected in EXPECTED_SIGNATURES.items():
        assert signature_text(functions[name]) == expected, name


def test_types_hints_are_not_enforced_at_run_time():
    # wrong argument types must behave exactly as before: no TypeError raised by the hints
    assert ecommerce.non_empty_text(5) is False and ecommerce.is_positive_int("3") is False
    assert ecommerce.is_valid_price("10") is False and ecommerce.is_valid_stock(2.5) is False
    odd = build_order(5, None, [("P1", "x")], 3.5)              # hinted str / str / list of (str, int) / str
    assert odd == {"order_id": 5, "customer": None, "items": [{"product_id": "P1", "quantity": "x"}],
                   "payment_status": 3.5}
    inv, done, res = reservation_setup()
    for bad_order in (None, 42, "text", ["x"], {"order_id": 1}):  # hinted Any: malformed input is rejected, not a crash
        assert process_order(bad_order, inv, done, res)["status"] == "rejected"
    assert ecommerce.to_cents(10) == 1000 and ecommerce.to_cents(10.5) == 1050
    assert ecommerce.add_money(1, 2.5) == 3.5
    assert inv["M1"]["stock"] == 10 and res == {} and done == set()


def test_types_module_compiles_and_uses_only_the_standard_library():
    source = inspect.getsource(ecommerce)
    compile(source, "ecommerce.py", "exec")                      # the compilation check
    tree = ast.parse(source)
    imported = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module.split(".")[0])
    assert imported == {"json", "os", "tempfile", "decimal", "typing"}
    assert not [node for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]     # still no classes


def test_types_features_still_work_with_the_hints():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, STORE_NAME)
        inv, done, res = reservation_setup()
        assert submit(m1_order("A", 6, "pending"), inv, done, res, storage_path=path)["status"] == "pending"
        assert inv["M1"]["stock"] == 10 and res["A"]["units"] == {"M1": 6}            # reserved, not deducted
        assert submit(m1_order("B", 6, "pending"), inv, done, res)["status"] == "rejected"   # no overselling
        paid = confirm_payment("A", inv, done, res, storage_path=path)
        assert paid["status"] == "paid" and inv["M1"]["stock"] == 4 and res == {}
        assert store_content(path) == {"processed_order_ids": ["A"]}                   # persisted
        assert confirm_payment("A", inv, done, res, storage_path=path)["status"] == "rejected"   # duplicate
        submit(m1_order("C", 2, "pending"), inv, done, res)
        assert cancel_pending_order("C", res)["status"] == "cancelled" and expire_pending_order("C", res)["status"] == "unchanged"
        results = process_all_orders(fresh_inventory(), get_starter_orders(), set(), {})
        assert build_report(results, fresh_inventory())["total_revenue"] == 1490.0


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