"""Value model: every number flowing through the HMI is a Reading, never a
raw int/float. See SPEC §5.1."""
from dataclasses import dataclass
from enum import Enum
import time


class Quality(Enum):
    GOOD = "good"
    STALE = "stale"
    BAD = "bad"


@dataclass
class Reading:
    tag: str
    value: float | bool | None
    quality: Quality = Quality.GOOD
    ts: float = 0.0

    def __post_init__(self):
        if self.ts == 0.0:
            self.ts = time.time()
