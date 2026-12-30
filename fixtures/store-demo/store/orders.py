from store.pricing import total

def checkout(db, customer, items):
    amount = total(items)
    with db:
        db.execute("CREATE TABLE IF NOT EXISTS orders(customer TEXT, amount INTEGER)")
        db.execute("INSERT INTO orders VALUES (?, ?)", (customer, amount))
    return amount
