"""Aermec MINIMODBUS10 protocol 2.2: zero-based addresses."""
from __future__ import annotations

from typing import Any

MAX_INDOOR_UNITS = 128
MAX_OUTDOOR_UNITS = 16
INDOOR_PRESENCE_COIL = 120
OUTDOOR_PRESENCE_COIL = 88

# The gateway uses different values when reading and writing operation mode.
MODE_READ = {
    1: "cool", 2: "dry", 3: "fan_only", 4: "heat",
    5: "auto", 6: "auto", 7: "heat", 8: "heat",
    9: "heat", 10: "dry", 11: "fan_only", 12: "cool", 13: "dry",
}
MODE_WRITE = {"cool": 1, "dry": 2, "fan_only": 3, "heat": 4, "auto": 5}

FAN_READ = {
    1: "stopped", 2: "very low", 3: "low", 4: "medium low",
    5: "medium", 6: "medium high", 7: "high", 8: "very high",
    9: "quiet 1", 10: "quiet 2", 11: "quiet 3",
}
FAN_WRITE = {
    "auto": 1, "low": 2, "medium low": 3, "medium": 4,
    "medium high": 5, "high": 6, "turbo": 7,
}


RESCAN_EVERY = 10
FAILURE_LIMIT = 5
# Seconds before each automatic recovery probe after polling is suspended.
# The last value repeats, so the probe keeps running hourly until the line is back.
PROBE_DELAYS = (300, 900, 1800, 3600)


def probe_delay(attempt: int, delays: tuple[int, ...] = PROBE_DELAYS) -> int:
    """Delay before probe number `attempt` (0-based), capped at the last value."""
    if attempt < 0:
        raise ValueError("Attempt must not be negative")
    return delays[min(attempt, len(delays) - 1)]


def should_rescan(cycle: int, every: int = RESCAN_EVERY) -> bool:
    """Re-read unit presence every `every` cycles; the first cycle follows setup's scan."""
    return cycle > 0 and cycle % every == 0


class FailureBreaker:
    """Suspend polling after too many consecutive failed update cycles.

    Only whole-cycle failures count; a single unit that does not answer does not.
    Once tripped it stays tripped until reset() is called explicitly.
    """

    def __init__(self, limit: int = FAILURE_LIMIT):
        if limit < 1:
            raise ValueError("Failure limit must be at least 1")
        self.limit = limit
        self.failures = 0
        self.tripped = False

    def record_failure(self) -> bool:
        """Register a failed cycle; return True only when this call trips the breaker."""
        if self.tripped:
            return False
        self.failures += 1
        if self.failures >= self.limit:
            self.tripped = True
            return True
        return False

    def record_success(self) -> None:
        if not self.tripped:
            self.failures = 0

    def reset(self) -> None:
        self.failures = 0
        self.tripped = False


def indoor_word(unit: int, word: int) -> int:
    """Translate an IDU 1 register into the corresponding IDU register."""
    if not 1 <= unit <= MAX_INDOOR_UNITS or not 102 <= word <= 126:
        raise ValueError("Invalid indoor unit or register")
    return word + 25 * (unit - 1)


def indoor_coil(unit: int, coil: int) -> int:
    if not 1 <= unit <= MAX_INDOOR_UNITS or not 288 <= coil <= 351:
        raise ValueError("Invalid indoor unit or coil")
    return coil + 64 * (unit - 1)


def outdoor_word(system: int, word: int) -> int:
    if not 1 <= system <= MAX_OUTDOOR_UNITS or not 3302 <= word <= 3311:
        raise ValueError("Invalid outdoor system or register")
    return word + 10 * (system - 1)


def outdoor_coil(system: int, coil: int) -> int:
    if not 1 <= system <= MAX_OUTDOOR_UNITS or not 8488 <= coil <= 8535:
        raise ValueError("Invalid outdoor system or coil")
    return coil + 48 * (system - 1)


def signed_tenths(value: int) -> float:
    """Decode presumed signed int16 tenths; verify on actual gateway."""
    if not 0 <= value <= 65535:
        raise ValueError("Invalid register value")
    return (value - 65536 if value >= 32768 else value) / 10


def temperature_word(value: float) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("Invalid temperature")
    if not 16 <= value <= 30 or abs(value * 10 - round(value * 10)) > 1e-6:
        raise ValueError("Temperature must be between 16 and 30 °C in 0.1 °C steps")
    return round(value * 10)


def decode_indoor(registers: list[int]) -> dict[str, Any]:
    """Decode 17 registers beginning at word 102."""
    if len(registers) < 17:
        raise ValueError("Short indoor response")
    power, mode, target, fan = registers[:4]
    outdoor = registers[16]
    ambient = signed_tenths(registers[14])
    outlet = registers[13] - 100
    return {
        "power": True if power == 0xAA else False if power == 0x55 else None,
        "mode": MODE_READ.get(mode),
        "mode_raw": mode,
        "target_temperature": target / 10 if 160 <= target <= 300 else None,
        "fan_mode": FAN_READ.get(fan),
        "fan_raw": fan,
        "current_temperature": ambient if -30 <= ambient <= 138 else None,
        "outlet_temperature": outlet if -30 <= outlet <= 138 else None,
        "outdoor_unit": outdoor if 1 <= outdoor <= MAX_OUTDOOR_UNITS else None,
    }
