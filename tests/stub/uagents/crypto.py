import hashlib
class Identity:
    def __init__(self, a): self.address = a
    @staticmethod
    def from_seed(seed, index):
        return Identity("agent1q" + hashlib.sha256(f"{seed}{index}".encode()).hexdigest()[:50])
