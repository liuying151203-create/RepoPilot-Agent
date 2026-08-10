from dataclasses import dataclass

from inventory import reserve_stock


@dataclass
class Order:
    sku: str
    quantity: int
    status: str = "created"


def create_order(sku: str, quantity: int) -> Order:
    reserve_stock(sku, quantity)
    return Order(sku=sku, quantity=quantity)


def cancel_order(order: Order) -> None:
    order.status = "cancelled"
