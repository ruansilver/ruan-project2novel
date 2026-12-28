class Desk:
    def __init__(self):
        self.stock = {"北库": [("B07", 5), ("W02", 2), ("R09", 1)]}
        self.cache = {}
        self.scans = 0

    def available(self, room, days):
        key = room
        saved = self.cache.get(key)
        if saved is not None:
            return saved
        self.scans += 1
        result = tuple(code for code, span in self.stock[room] if span >= days)
        self.cache[key] = result
        return result
