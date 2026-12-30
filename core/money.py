"""Money is stored as integer paise. Floating point is never used."""


def rupees(value: int) -> int:
    """Convert whole rupees to paise."""
    return value * 100


def whole(paise: int) -> int:
    """Convert paise to whole rupees for the legacy storefront contract."""
    quotient, remainder = divmod(paise, 100)
    if remainder:
        raise ValueError("Amount is not a whole rupee.")
    return quotient


def grouped(n: int) -> str:
    """Indian digit grouping: 1234567 -> 12,34,567."""
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    parts: list[str] = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if n < 0 else "") + ",".join([*parts, tail])


def display(paise: int) -> str:
    sign, value = ("-" if paise < 0 else ""), abs(paise)
    fraction = f".{value % 100:02d}" if value % 100 else ""
    return f"{sign}₹{grouped(value // 100)}{fraction}"


def allocate(total: int, weights: list[int]) -> list[int]:
    """Split a total by weight. The parts always add up to the total."""
    denominator = sum(weights)
    if not denominator:
        return [0] * len(weights)
    parts, running, before = [], 0, 0
    for w in weights:
        running += w
        after = (2 * total * running + denominator) // (2 * denominator)
        parts.append(after - before)
        before = after
    return parts
