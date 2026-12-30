"""Save a sample order and show the receipt."""
import sqlite3
from store.orders import checkout

def main():
    db = sqlite3.connect("orders.sqlite")
    try:
        cents = checkout(db, "Sam", [(350, 2), (100, 1)])
        print(f"Order saved for Sam. Total ${cents / 100:.2f}")
    finally:
        db.close()

if __name__ == "__main__":
    main()
