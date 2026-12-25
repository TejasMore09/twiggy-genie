"""What the weather means for food. A fixed rule, so no model is involved."""

from dataclasses import dataclass
from enum import StrEnum

COLD_UP_TO = 18
HOT_FROM = 33

# The codes of the World Meteorological Organization that our cities can have. Another code only
# leaves out the word: "24°C in Pune".
_SKIES = {
    "clear": {0, 1},
    "cloudy": {2, 3},
    "foggy": {45, 48},
    "raining": {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82},
    "stormy": {95, 96, 97, 99},
}
_WET = {"raining", "stormy"}


class Feel(StrEnum):
    RAINY = "rainy"
    COLD = "cold"
    HOT = "hot"


@dataclass(frozen=True)
class Weather:
    celsius: float
    code: int

    @property
    def sky(self) -> str | None:
        return next((name for name, codes in _SKIES.items() if self.code in codes), None)

    @property
    def feel(self) -> Feel | None:
        """None for weather that is no reason to eat something else."""
        if self.sky in _WET:
            return Feel.RAINY
        if self.celsius <= COLD_UP_TO:
            return Feel.COLD
        return Feel.HOT if self.celsius >= HOT_FROM else None

    def text(self, city: str) -> str:
        degrees = f"{round(self.celsius)}°C"
        return f"{degrees} and {self.sky} in {city}" if self.sky else f"{degrees} in {city}"
