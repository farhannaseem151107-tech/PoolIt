"""Deterministic cost allocation: delivery is split by order subtotal."""
from decimal import Decimal, ROUND_HALF_UP


def allocate_delivery(members, delivery_fee):
    total = sum(Decimal(str(m["subtotal"])) for m in members)
    fee = Decimal(str(delivery_fee))
    if not members:
        return []
    if total <= 0:
        # No submitted items yet: divide evenly, assigning any cent remainder in order.
        base = (fee / len(members)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        shares = [base] * len(members)
        shares[-1] += fee - sum(shares)
    else:
        shares = [(fee * Decimal(str(m["subtotal"])) / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) for m in members]
        shares[-1] += fee - sum(shares)
    return [{"name": m["name"], "subtotal": float(Decimal(str(m["subtotal"]))), "delivery_share": float(share),
             "items": m["items"], "total": float(Decimal(str(m["subtotal"])) + share), "saving": float(max(Decimal("0"), fee - share))}
            for m, share in zip(members, shares)]
