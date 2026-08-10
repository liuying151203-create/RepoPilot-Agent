_available: dict[str, int] = {"sku-1": 10}


def reserve_stock(sku: str, quantity: int) -> None:
    _available[sku] -= quantity


def restore_stock(sku: str, quantity: int) -> None:
    _available[sku] += quantity


def available_stock(sku: str) -> int:
    return _available[sku]
