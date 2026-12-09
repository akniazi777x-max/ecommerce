"""Tests for ecommerce.py. Run with:  python test_ecommerce.py"""

from ecommerce import (
    add_money, build_order, build_report, format_report, get_discount_rate,
    get_shipping_cost, get_starter_orders, get_starter_products,
    prepare_inventory, process_all_orders,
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
    assert report["total_revenue"] == 1490.0       # 1062.50 + 427.50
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
    orders = [build_order("D2", "Ali", [("P002", 1)], "pending"),
              build_order("D2", "Ali", [("P002", 1)], "paid")]
    results, inv = run(orders)
    assert [r["status"] for r in results] == ["pending", "rejected"]
    assert inv["P002"]["stock"] == 50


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
        "B2": {"name": "ZeroPrice", "price": 0, "category": "Misc", "stock": 5},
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
    assert list(inventory) == ["G1"]
    assert len(problems) == 11                      # every bad product is reported
    results = process_all_orders(inventory, [build_order("X1", "Ali", [("B1", 1)], "paid"),
                                             build_order("X2", "Ali", [("G1", 1)], "paid")])
    assert [r["status"] for r in results] == ["rejected", "paid"]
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