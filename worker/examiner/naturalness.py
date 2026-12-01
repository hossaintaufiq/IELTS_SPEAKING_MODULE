"""Short neutral acknowledgements between questions."""
from __future__ import annotations

import random

SHORT = ["Okay.", "Thank you."]
MEDIUM = ["Okay.", "Thank you."]
LONG = ["Thank you.", "Okay."]
NEW_TOPIC = ["Thank you.", "Okay, thank you."]
TOPIC_PROBABILITY = 0.5


class AckPicker:
    def __init__(self, rng: random.Random, probability: float = 0.12, min_gap: int = 0):
        self.rng, self.probability, self.min_gap, self._last = rng, probability, min_gap, ""
        self._since = 10 ** 6

    def pick(self, answer: str, topic_change: bool = False) -> str:
        """Return an acknowledgement, usually empty."""
        if self.probability <= 0:
            return ""
        self._since += 1
        chance = max(self.probability, TOPIC_PROBABILITY) if topic_change else self.probability
        if self._since <= self.min_gap or self.rng.random() >= chance:
            return ""
        words = len(answer.split())
        pool = NEW_TOPIC if topic_change else SHORT if words <= 5 else LONG if words >= 25 else MEDIUM
        choices = [p for p in pool if p != self._last] or pool
        self._last = self.rng.choice(choices)
        self._since = 0
        return self._last
