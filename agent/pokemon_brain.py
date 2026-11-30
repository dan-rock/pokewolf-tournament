"""Pokémon memory and analysis for the VGC doubles draft format.

Remembers both rosters' types from Team Preview (the only place the server
lists types) and annotates each doubles-turn option with computed facts: type
effectiveness against every opponent target, STAB, and warnings for moves that
also hit your ally. The LLM still chooses; this just saves it from doing type
arithmetic under a clock.
"""

from __future__ import annotations

from typing import Any

from altruagent import GameState

from .typechart import ABILITY_IMMUNITIES, describe, effectiveness, norm

# Spread moves that also hit your own ally in doubles.
ALLY_HITTING_SPREAD = {
    "earthquake", "magnitude", "bulldoze", "surf", "discharge", "lavaplume", "explosion", "selfdestruct",
    "mistyexplosion", "boomburst", "sludgewave", "petalblizzard", "searingshot", "teeterdance", "parabolic",
}


class PokemonBrain:
    def __init__(self) -> None:
        self.types: dict[str, list[str]] = {}      # species id -> types
        self.abilities: dict[str, str] = {}        # species id -> known ability
        self.my_species: set[str] = set()
        self.opp_species: set[str] = set()

    # -- memory -------------------------------------------------------------------

    def observe(self, state: GameState) -> None:
        obs = state.raw.get("observation")
        if not isinstance(obs, dict):
            return
        for key, mine in (("your_roster", True), ("opponent_roster", False)):
            for mon in obs.get(key) or []:
                self._learn(mon, mine)
        for key in ("active_pokemon", "opponent_active_pokemon"):
            mons = obs.get(key)
            for mon in mons if isinstance(mons, list) else [mons]:
                self._learn(mon, key == "active_pokemon")
        for key, mine in (("team", True), ("opponent_team", False)):
            team = obs.get(key)
            if isinstance(team, dict):
                for mon in team.values():
                    self._learn(mon, mine)

    def _learn(self, mon: Any, mine: bool) -> None:
        if not isinstance(mon, dict):
            return
        sid = norm(mon.get("species") or mon.get("name"))
        if not sid:
            return
        (self.my_species if mine else self.opp_species).add(sid)
        types = mon.get("types")
        if isinstance(types, list) and types:
            self.types[sid] = [str(t) for t in types if t]
        if mon.get("ability"):
            self.abilities[sid] = norm(mon.get("ability"))

    # -- analysis -------------------------------------------------------------------

    def _mult(self, move_type: Any, species: Any) -> float | None:
        sid = norm(species)
        mult = effectiveness(move_type, self.types.get(sid, []))
        immune_type = ABILITY_IMMUNITIES.get(self.abilities.get(sid, ""))
        if mult is not None and immune_type and immune_type == norm(move_type):
            return 0.0
        return mult

    def team_preview_facts(self, state: GameState) -> dict:
        obs = state.raw.get("observation") if isinstance(state.raw.get("observation"), dict) else {}
        mine = [m for m in obs.get("your_roster") or [] if isinstance(m, dict)]
        theirs = [m for m in obs.get("opponent_roster") or [] if isinstance(m, dict)]
        rows = []
        for m in mine:
            moves = [mv for mv in (m.get("moves") or []) if isinstance(mv, dict)]
            row = {"species": m.get("species"), "types": m.get("types"), "base_speed": (m.get("base_stats") or {}).get("spe")}
            weak_to = []
            for o in theirs:
                # how badly each opponent's STAB types hit this Pokémon
                worst = max((effectiveness(t, m.get("types") or []) or 1.0) for t in (o.get("types") or ["normal"]))
                if worst >= 2:
                    weak_to.append(f"{o.get('species')} STAB x{worst:g}")
            row["threatened_by"] = weak_to
            if moves:
                row["super_effective_on"] = sorted({
                    o.get("species") for o in theirs for mv in moves
                    if (effectiveness(mv.get("type"), o.get("types") or []) or 1) >= 2 and (mv.get("base_power") or 0) > 0
                })
            rows.append(row)
        return {
            "your_roster_matchups": rows,
            "opponent_roster": [{"species": o.get("species"), "types": o.get("types"),
                                 "base_speed": (o.get("base_stats") or {}).get("spe")} for o in theirs],
        }

    def annotate_option(self, option: dict, user_species: Any) -> dict:
        """Return a copy of a doubles move option with effectiveness notes added."""
        if option.get("type") != "move":
            if option.get("type") == "switch":
                sid = norm(option.get("species"))
                if sid in self.types:
                    return {**option, "switch_in_types": self.types[sid]}
            return option
        move_type = option.get("move_type") or option.get("type_of_move")
        user_types = [norm(t) for t in self.types.get(norm(user_species), [])]
        notes: dict[str, Any] = {}
        if move_type:
            notes["stab"] = norm(move_type) in user_types
        per_target = []
        for t in option.get("target_options") or []:
            if not isinstance(t, dict):
                continue
            side, species = t.get("side"), t.get("species")
            if side in ("opponent", "ally") and species:
                mult = self._mult(move_type, species)
                per_target.append({"target": t.get("target"), "who": f"{side.upper()} {species}", "effect": describe(mult)})
        if per_target:
            notes["vs_targets"] = per_target
        mid = norm(option.get("move_id"))
        if mid in ALLY_HITTING_SPREAD:
            notes["warning"] = "spread move: ALSO HITS YOUR ALLY"
        if (option.get("base_power") or 0) == 0 and option.get("category") in ("status", "Status"):
            notes["status_move"] = True
        return {**option, "analysis": notes} if notes else option

    def battle_summary(self, state: GameState) -> dict:
        obs = state.raw.get("observation") if isinstance(state.raw.get("observation"), dict) else {}

        def brief(mon: Any) -> Any:
            if not isinstance(mon, dict):
                return mon
            return {k: mon.get(k) for k in ("species", "current_hp_fraction", "status", "boosts", "types", "item", "ability")
                    if mon.get(k) not in (None, {}, [])}

        mine = obs.get("active_pokemon")
        theirs = obs.get("opponent_active_pokemon")
        return {
            "turn": obs.get("turn"),
            "weather": obs.get("weather"),
            "fields": obs.get("fields"),
            "your_side_conditions": obs.get("side_conditions"),
            "opponent_side_conditions": obs.get("opponent_side_conditions"),
            "your_active": [brief(m) for m in mine] if isinstance(mine, list) else brief(mine),
            "opponent_active": [brief(m) for m in theirs] if isinstance(theirs, list) else brief(theirs),
            "clock": obs.get("clock"),
        }

    def bank_seconds_left(self, state: GameState) -> float | None:
        obs = state.raw.get("observation")
        clock = obs.get("clock") if isinstance(obs, dict) else None
        value = clock.get("bank_seconds_left") if isinstance(clock, dict) else None
        return float(value) if isinstance(value, (int, float)) else None
