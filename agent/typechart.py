"""Gen 9 type effectiveness chart (attacking type -> defending type -> multiplier).

Used to annotate Pokémon move options with computed facts before the LLM decides.
Only non-1x entries are listed.
"""

from __future__ import annotations

_CHART: dict[str, dict[str, float]] = {
    "normal": {"rock": 0.5, "ghost": 0, "steel": 0.5},
    "fire": {"fire": 0.5, "water": 0.5, "grass": 2, "ice": 2, "bug": 2, "rock": 0.5, "dragon": 0.5, "steel": 2},
    "water": {"fire": 2, "water": 0.5, "grass": 0.5, "ground": 2, "rock": 2, "dragon": 0.5},
    "electric": {"water": 2, "electric": 0.5, "grass": 0.5, "ground": 0, "flying": 2, "dragon": 0.5},
    "grass": {"fire": 0.5, "water": 2, "grass": 0.5, "poison": 0.5, "ground": 2, "flying": 0.5, "bug": 0.5,
              "rock": 2, "dragon": 0.5, "steel": 0.5},
    "ice": {"fire": 0.5, "water": 0.5, "grass": 2, "ice": 0.5, "ground": 2, "flying": 2, "dragon": 2, "steel": 0.5},
    "fighting": {"normal": 2, "ice": 2, "poison": 0.5, "flying": 0.5, "psychic": 0.5, "bug": 0.5, "rock": 2,
                 "ghost": 0, "dark": 2, "steel": 2, "fairy": 0.5},
    "poison": {"grass": 2, "poison": 0.5, "ground": 0.5, "rock": 0.5, "ghost": 0.5, "steel": 0, "fairy": 2},
    "ground": {"fire": 2, "electric": 2, "grass": 0.5, "poison": 2, "flying": 0, "bug": 0.5, "rock": 2, "steel": 2},
    "flying": {"electric": 0.5, "grass": 2, "fighting": 2, "bug": 2, "rock": 0.5, "steel": 0.5},
    "psychic": {"fighting": 2, "poison": 2, "psychic": 0.5, "dark": 0, "steel": 0.5},
    "bug": {"fire": 0.5, "grass": 2, "fighting": 0.5, "poison": 0.5, "flying": 0.5, "psychic": 2, "ghost": 0.5,
            "dark": 2, "steel": 0.5, "fairy": 0.5},
    "rock": {"fire": 2, "ice": 2, "fighting": 0.5, "ground": 0.5, "flying": 2, "bug": 2, "steel": 0.5},
    "ghost": {"normal": 0, "psychic": 2, "ghost": 2, "dark": 0.5},
    "dragon": {"dragon": 2, "steel": 0.5, "fairy": 0},
    "dark": {"fighting": 0.5, "psychic": 2, "ghost": 2, "dark": 0.5, "fairy": 0.5},
    "steel": {"fire": 0.5, "water": 0.5, "electric": 0.5, "ice": 2, "rock": 2, "steel": 0.5, "fairy": 2},
    "fairy": {"fire": 0.5, "fighting": 2, "poison": 0.5, "dragon": 2, "dark": 2, "steel": 0.5},
}

# Abilities that make a Pokémon immune to a move type (common in VGC).
ABILITY_IMMUNITIES: dict[str, str] = {
    "levitate": "ground", "flashfire": "fire", "waterabsorb": "water", "stormdrain": "water",
    "dryskin": "water", "voltabsorb": "electric", "lightningrod": "electric", "motordrive": "electric",
    "sapsipper": "grass", "eartheater": "ground", "wellbakedbody": "fire",
}


def norm(name: object) -> str:
    """Showdown-style id: lowercase letters and digits only."""
    return "".join(ch for ch in str(name or "").lower() if ch.isalnum())


def effectiveness(move_type: object, defender_types: list) -> float | None:
    """Multiplier of a move type against a list of defending types, or None if unknown."""
    attack = norm(move_type)
    types = [norm(t) for t in defender_types or [] if t]
    if attack not in _CHART and attack not in {"normal"}:
        if attack == "" or not types:
            return None
    if not types:
        return None
    mult = 1.0
    row = _CHART.get(attack, {})
    for t in types:
        mult *= row.get(t, 1.0)
    return mult


def describe(mult: float | None) -> str:
    if mult is None:
        return "unknown effectiveness"
    if mult == 0:
        return "NO EFFECT (immune)"
    if mult >= 4:
        return "4x super effective"
    if mult >= 2:
        return "2x super effective"
    if mult <= 0.25:
        return "0.25x (doubly resisted)"
    if mult < 1:
        return "0.5x (resisted)"
    return "1x neutral"
