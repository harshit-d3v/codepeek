"""Divide a request's source allowance fairly without dropping exact source locations."""


class SourceBudget:
    def __init__(self, calls, requested, full):
        self.full = full
        self.count = sum(c["op"] in ("context", "tests", "body") for c in calls)
        explicit = sum(c.get("tokens", 0) for c in calls if c["op"] in ("context", "tests"))
        if explicit > 16000:
            raise ValueError("too many requested tokens")
        self.remaining = requested if requested is not None else max(4000, explicit)
        if self.count > self.remaining or (full and requested is not None):
            raise ValueError("invalid source allowance")

    def share(self):
        # A small result releases the unused share to the remaining operations.
        offer = self.remaining // self.count
        self.count -= 1
        return offer

    def context(self, handler, db, root, params):
        offer = self.share()
        data = handler(db, root, *params[:-1], min(offer, params[-1]))
        self.remaining -= data["estimated_tokens"]
        return data

    def bodies(self, reader, rows, notes, slot):
        offer = self.share()
        if self.full:
            return [reader.get(row, True) for row in rows]
        if len(rows) > 3:
            notes[slot] = {
                "reason": "ambiguous",
                "use": "query a qualified name or page with limit <= 3",
                "choices": [[r["qualified"], r["path"], r["line"]] for r in rows[:5]],
            }
            return []
        result = []
        for row in rows:
            data = reader.get(row, False)
            size = (len(data[3].encode()) + 3) // 4
            if size > offer:
                # Keep an exact range. Never present an incomplete function as the source.
                notes[slot] = {"reason": "source budget", "use": "read the range or raise budget"}
                data = data[:3]
            else:
                self.remaining -= size
                offer -= size
            result.append(data)
        return result
