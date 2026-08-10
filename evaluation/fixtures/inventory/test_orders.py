from inventory import available_stock
from orders import cancel_order, create_order


def test_cancel_order_restores_reserved_stock() -> None:
    before = available_stock("sku-1")
    order = create_order("sku-1", 2)

    cancel_order(order)

    assert available_stock("sku-1") == before


if __name__ == "__main__":
    test_cancel_order_restores_reserved_stock()
