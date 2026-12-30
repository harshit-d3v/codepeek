"""All prices are integer cents."""

def total(items):
    if any(price < 0 or count < 1 for price, count in items):
        raise ValueError("Invalid price or quantity")
    return sum(price * count for price, count in items)
