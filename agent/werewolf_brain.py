"""Werewolf memory and analysis.

Turns the raw server state into a compact, seat-numbered briefing for the LLM
(my role, allies, seer results, deaths with revealed roles, the vote record,
wolf counts and per-player evidence). The LLM still makes every decision; this
module only organizes facts and rejects answers that break our own strategy
rules (so the agent retries instead of, say, a wolf voting for its ally).
"""

from __future__ import annotations

import re
from typing import Any

from altruagent import GameState, LegalAction

from examples.llm.base import InvalidChoice

_SEAT = re.compile(r"Player\s*(\d+)", re.I)
_ROLE = re.compile(r"Your role:\s*([A-Za-z]+)", re.I)
_FELLOW = re.compile(r"Your fellow wolves:\s*([^\n]*)", re.I)
_INVEST = re.compile(r"Player\s*(\d+)\s+is\s+(wolf|villager)", re.I)
_CLAIM_WORDS = re.compile(r"\b(seer|investigat\w*|checked|cleared|inspected|my results?|my checks?)\b", re.I)
_EXPLICIT_CLAIM = re.compile(
    r"\b(?:i am|i'm|im)\s+(?:the\s+|a\s+)?(?:real\s+|true\s+|actual\s+)?seer\b|\bseer here\b|\bi(?:'m| am)? claiming (?:to be )?(?:the )?seer\b"
    r"|\bmy (?:seer )?(?:check|result|investigation)s?\b|\bi (?:investigated|checked|inspected|looked at) (?:Player|P)\s*\d"
    r"|(?:^|[.!?]\s+)as (?:the )?seer\s*,",
    re.I,
)
_NOT_SEER = re.compile(r"\b(?:i am|i'm|im)\s+not\s+(?:the\s+|a\s+)?seer\b|\bnot the seer\b", re.I)
_SEAT_REF = r"(?:Player|P|seat)\s*(\d+)"
_ACCUSE = re.compile(
    r"\b(?:vot\w*|suspect\w*|suspicious|wolf|wolves|eliminat\w*|lynch\w*|favou?r\w*|coordinat\w*|push\w*|target\w*|lying|liar|fake)\b",
    re.I,
)
_CLAIM_PAIR = re.compile(
    _SEAT_REF + r"\b[^.;!?\n]{0,45}?\b(not (?:a |the )?(?:wolf|werewolf)|werewolf|wolf|evil|guilty|scum|villager|innocent|good|clean|town)\b",
    re.I,
)
_WOLF_WORDS = {"werewolf", "wolf", "evil", "guilty", "scum"}
_NON_EVIDENCE = re.compile(
    r"\b(silen\w*|quiet\w*|inactiv\w*|unresponsive|not (?:been )?(?:engag\w*|participat\w*|contribut\w*)|"
    r"lack of (?:engagement|participation|contribution\w*)|"
    r"(?:haven'?t|hasn'?t|have not|has not) (?:said|spoken|contributed|engaged|participated))\b",
    re.I,
)
_NEGATED = re.compile(r"\b(?:no|not|any|without|never)\b|n't\b", re.I)
_PAST_VOTE = re.compile(r"\bvot(?:ing|e) (?:pattern|record|history|behaviou?r)s?\b|\b(?:yesterday|last (?:vote|day))\b", re.I)
_LEAK = re.compile(
    r"\b(i am|i'm|im) (a |the )?(wolf|werewolf)\b|(?:^|[.!?]\s+)as (a |the )?(wolf|werewolf)\b|\bfellow wol|\bmy (wolf )?(partner|ally|allies|teammate)\b|\bwe wolves\b",
    re.I,
)


def _observation_text(state: GameState) -> str:
    obs = state.raw.get("observation")
    if isinstance(obs, str):
        return obs
    if isinstance(obs, dict):
        for key in ("text", "observation", "description"):
            if isinstance(obs.get(key), str):
                return obs[key]
        return str(obs)
    return ""


def default_wolf_count(players: int) -> int:
    """The platform's default deal: 2 wolves up to 11 players, 3 for 12-15, 4 for 16."""
    if players >= 16:
        return 4
    if players >= 12:
        return 3
    return 2


class WerewolfBrain:
    def __init__(self) -> None:
        self.role: str | None = None
        self.allies: set[int] = set()
        self.seer_results: dict[int, str] = {}
        self.day: int | None = None
        self.me: int | None = None
        self._announced: dict[int, str] = {}

    # -- reading the state -----------------------------------------------------------

    def observe(self, state: GameState) -> list[str]:
        """Update from the state; return new private seer results (for the log)."""
        before = dict(self.seer_results)
        gs = state.raw.get("game_state") if isinstance(state.raw.get("game_state"), dict) else {}
        self.day = gs.get("day") if isinstance(gs.get("day"), int) else self.day
        if isinstance(state.raw.get("your_position"), int):
            self.me = state.raw["your_position"]
        text = _observation_text(state)
        role = _ROLE.search(text)
        if role:
            self.role = role.group(1).lower()
        fellow = _FELLOW.search(text)
        if fellow:
            self.allies |= {int(s) for s in _SEAT.findall(fellow.group(1))}
        if self.role == "seer":
            line = re.search(r"Your investigations:([^\n]*)", text, re.I)
            if line:
                for seat, verdict in _INVEST.findall(line.group(1)):
                    self.seer_results[int(seat)] = verdict.lower()
        return [f"Player{s} is {v}" for s, v in self.seer_results.items() if before.get(s) != v]

    @staticmethod
    def seer_claims(transcript: list[dict]) -> dict[int, dict[int, str]]:
        """Public seer claims: claimer seat -> {checked seat: 'wolf'|'villager'}.
        A player who says they are the seer is recorded even before giving results."""
        claims: dict[int, dict[int, str]] = {}
        for msg in transcript:
            if msg.get("to") != "everyone":
                continue
            sender = _SEAT.match(str(msg.get("from") or ""))
            text = str(msg.get("text") or "")
            if not sender or not _EXPLICIT_CLAIM.search(text) or _NOT_SEER.search(text):
                continue
            who = int(sender.group(1))
            found: dict[int, str] = {}
            for seat, verdict in _CLAIM_PAIR.findall(text):
                v = verdict.lower()
                found[int(seat)] = "villager" if v.startswith("not") or v not in _WOLF_WORDS else "wolf"
            found.pop(who, None)
            if found or re.search(r"\bseer\b", text, re.I):
                claims.setdefault(who, {}).update(found)
        return claims

    @staticmethod
    def attention(transcript: list[dict], recent: int = 30) -> dict[int, set[str]]:
        """Seat -> distinct other players who pushed against that seat in recent public messages.

        Only sentences that sound like pressure count (vote, suspect, wolf, eliminate...). Questions
        and neutral mentions ("Player0, who are you leaning toward?") do not.
        """
        out: dict[int, set[str]] = {}
        for msg in transcript[-recent:]:
            if msg.get("to") != "everyone":
                continue
            sender = str(msg.get("from") or "")
            for sentence in re.split(r"(?<=[.!?])\s+", str(msg.get("text") or "")):
                if sentence.rstrip().endswith("?") or not _ACCUSE.search(sentence):
                    continue
                for seat in {int(x) for x in re.findall(_SEAT_REF, sentence, re.I)}:
                    if sender != f"Player{seat}":
                        out.setdefault(seat, set()).add(sender)
        return out

    def briefing(self, state: GameState, transcript: list[dict] | None = None) -> dict[str, Any]:
        raw = state.raw
        me = raw.get("your_position")
        players = [p for p in raw.get("players") or [] if isinstance(p, dict) and isinstance(p.get("position"), int)]
        n = len(players) or (raw.get("seat_count") or 0)
        seat_of = _name_map(players)
        gs = raw.get("game_state") if isinstance(raw.get("game_state"), dict) else {}

        alive = sorted(s for s in (seat_of(x) for x in gs.get("alive") or []) if s is not None)
        dead = []
        revealed: dict[int, str] = {}
        for d in gs.get("dead") or []:
            seat = seat_of(d.get("player"))
            if seat is None:
                continue
            revealed[seat] = str(d.get("role") or "").lower()
            dead.append({"player": f"Player{seat}", "role": d.get("role"), "day": d.get("day"), "cause": d.get("cause")})

        votes_by_day = []
        no_elim_streak = 0
        evidence: dict[int, dict[str, list[str]]] = {}
        scored_votes: list[tuple[int, int, Any, bool]] = []  # (voter, target, day, joined the majority)
        for day in gs.get("vote_history") or []:
            line = []
            cast = [seat_of(t) for t in (day.get("votes") or {}).values()]
            cast = [t for t in cast if t is not None]
            for voter, target in (day.get("votes") or {}).items():
                v, t = seat_of(voter), seat_of(target)
                if v is None:
                    continue
                tgt = "abstain" if t is None else f"Player{t}"
                if t is not None:
                    scored_votes.append((v, t, day.get("day"), 2 * cast.count(t) > len(cast)))
                line.append(f"Player{v}->{tgt}")
                ev = evidence.setdefault(v, {"voted_revealed_wolf": [], "voted_revealed_villager_side": [], "abstained": []})
                if t is None:
                    ev["abstained"].append(f"day {day.get('day')}")
                elif revealed.get(t) == "wolf":
                    ev["voted_revealed_wolf"].append(f"day {day.get('day')} (Player{t})")
                elif t in revealed:
                    ev["voted_revealed_villager_side"].append(f"day {day.get('day')} (Player{t} was {revealed[t]})")
            elim = seat_of(day.get("eliminated"))
            votes_by_day.append({"day": day.get("day"), "votes": sorted(line), "eliminated": f"Player{elim}" if elim is not None else None})
            no_elim_streak = 0 if elim is not None else no_elim_streak + 1

        total_wolves = (len(self.allies) + 1) if self.role == "wolf" else default_wolf_count(n)
        dead_wolves = sum(1 for r in revealed.values() if r == "wolf")
        wolves_alive = max(total_wolves - dead_wolves, 0)
        others_alive = max(len(alive) - wolves_alive, 0)

        living_evidence = {
            f"Player{s}": {k: v for k, v in evidence.get(s, {}).items() if v}
            for s in alive if s != me and any(evidence.get(s, {}).values())
        }

        brief: dict[str, Any] = {
            "you": f"Player{me}",
            "your_role": self.role,
            "players_at_table": n,
            "sub_phase": gs.get("phase"),
            "day": gs.get("day"),
            "alive": [f"Player{s}" for s in alive],
            "dead_with_revealed_roles": dead,
            "vote_record": votes_by_day,
            "wolves_total_estimate": total_wolves,
            "wolves_still_alive_estimate": wolves_alive,
            "non_wolves_alive_estimate": others_alive,
            "days_in_a_row_without_elimination": no_elim_streak,
            "evidence_from_votes_of_living_players": living_evidence,
        }
        transcript = transcript or []
        all_claims = self.seer_claims(transcript)
        claims = {c: r for c, r in all_claims.items() if c in alive or c == me}
        claim_order = list(all_claims)  # dicts keep first-claim order
        attention = self.attention(transcript)
        if claims:
            brief["public_seer_claims"] = {
                f"Player{c}": {f"Player{t}": v for t, v in sorted(r.items())} for c, r in sorted(claims.items())
            }
        living_claimants = [c for c in claims if c in alive]
        # There is only one seer. Once the real seer is dead and revealed, every living claimant is lying.
        dead_seers = [s for s, r in revealed.items() if r == "seer"]
        liars = [c for c in living_claimants if c != me] if dead_seers else []
        def side(role: str) -> str:
            return "wolf" if role == "wolf" else "villager"
        contradicted = [c for c in living_claimants if c != me and any(
            t in revealed and side(revealed[t]) != v for t, v in claims[c].items())]
        uncontested = (living_claimants[0] if len(living_claimants) == 1 and not dead_seers
                       and living_claimants[0] not in contradicted else None)
        if liars:
            brief["proven_false_seer_claims"] = (
                f"The real seer, Player{dead_seers[0]}, is dead and revealed, and there is only one seer. So "
                + ", ".join(f"Player{c}" for c in liars)
                + " lied about being the seer: very likely a wolf. Ignore their 'results' and vote them out."
            )
        elif uncontested is not None and uncontested != me:
            brief["uncontested_seer_claim"] = (
                f"Player{uncontested} is the only living seer claimant. Unless the record contradicts them, treat their "
                f"results as true: do not vote for players they cleared, and vote for any wolf they named."
            )
        elif len(living_claimants) >= 2:
            brief["contested_seer_claims"] = (
                "Several players claim seer, so at least one is lying (most likely a wolf). Order of claims: "
                + ", ".join(f"Player{c}" for c in claim_order if c in living_claimants)
                + ". Compare their results with revealed roles; the later counter-claimer is more often the fake."
            )
        self._claims, self._alive, self._me = claims, alive, me
        self._seer_dead = bool(dead_seers)
        self._unprotected = set(liars) | set(contradicted)
        self._has_votes = bool(votes_by_day)
        self._accusers = attention.get(me, set())
        self._attention = attention

        # Heuristic suspicion scores: an input for the model, not a decision.
        scores: dict[int, int] = {}
        reasons: dict[int, list[str]] = {}

        def bump(seat, pts, why):
            scores[seat] = scores.get(seat, 0) + pts
            reasons.setdefault(seat, []).append(f"{'+' if pts > 0 else ''}{pts} {why}")

        for s_ in alive:
            if s_ == me:
                continue
            for v, t, d, majority in scored_votes:
                if t not in revealed:
                    continue
                # Joining a big majority says little; so does a Day 1 vote (cast with almost no information).
                pts = 1 if majority or d == 1 else 2
                if v == s_ and revealed[t] == "wolf":
                    bump(s_, -pts, f"voted for revealed wolf Player{t} on day {d}" + (" (with the majority)" if majority else ""))
                elif v == s_:
                    bump(s_, pts, f"voted for revealed {revealed[t]} Player{t} on day {d}" + (" (with the majority)" if majority else ""))
            for v, t, d, majority in scored_votes:
                if t == s_ and revealed.get(v) == "wolf" and not majority:
                    bump(s_, -1, f"revealed wolf Player{v} voted for them on day {d} (wolves rarely vote a partner)")
        if uncontested is not None and uncontested != me:
            for t, v in claims[uncontested].items():
                if t in alive and t != me:
                    bump(t, 4 if v == "wolf" else -4, f"seer-claim result: {v} (from Player{uncontested})")
            bump(uncontested, -3, "uncontested seer claim")
        for c in contradicted:
            if c not in liars:
                bump(c, 3, "a seer result they claimed conflicts with a revealed role (check it)")
        for c in liars:
            bump(c, 6, f"claims seer, but the real seer Player{dead_seers[0]} is already revealed dead (proven lie)")
        if len(living_claimants) >= 2 and not liars:
            for c in claim_order[1:]:
                if c in living_claimants and c != me:
                    bump(c, 3, "counter-claimed seer after someone else")
        if self.role == "seer":
            for t, v in self.seer_results.items():
                if t in alive:
                    bump(t, 10 if v == "wolf" else -10, f"YOUR OWN check: {v}")
            for c in living_claimants:
                if c != me:
                    bump(c, 10, "falsely claims seer (you are the seer)")
        self._ranked = sorted((s_ for s_ in alive if s_ != me), key=lambda s_: (-scores.get(s_, 0), s_))
        if self.role != "wolf":
            ranked_s = self._ranked
            brief["suspicion_scores_heuristic"] = [
                {"player": f"Player{s_}", "score": scores.get(s_, 0), "why": reasons.get(s_, ["no evidence yet"])}
                for s_ in ranked_s
            ]

        # Alerts the model must not miss.
        key: list[str] = []
        self._reveal_ok = False
        if self.role == "seer":
            others = [c for c in living_claimants if c != me]
            cleared_attacked = [t for t, v in self.seer_results.items()
                                if v == "villager" and t in alive and len(attention.get(t, ())) >= 2]
            found_wolves = [t for t, v in self.seer_results.items() if v == "wolf" and t in alive]
            self._reveal_ok = bool(others or cleared_attacked or found_wolves or len(self._accusers) >= 2
                                   or (wolves_alive and others_alive - wolves_alive <= 1))
            if others:
                key.append(f"Player{others[0]} claims seer but YOU are the seer: they are lying. Counter-claim NOW with all your results.")
            if found_wolves:
                key.append(f"You found wolf Player{found_wolves[0]}: claim seer, name them, and get the village to vote them out.")
            if cleared_attacked:
                key.append(f"Players are pushing Player{cleared_attacked[0]}, whom YOU cleared as a villager. Reveal now and defend them.")
            if len(self._accusers) >= 2:
                key.append("Several players are naming you. If you may be voted out, claim seer now with all your results.")
        if liars and self.role == "villager":
            key.append(f"Player{liars[0]} claims seer, but the real seer Player{dead_seers[0]} is already dead and revealed. "
                       f"Player{liars[0]} is lying: vote them out.")
        if self.role == "wolf":
            named = [(c, t) for c, r in claims.items() for t, v in r.items()
                     if v == "wolf" and (t == me or t in self.allies) and c in alive]
            ally_claimants = [a for a in self.allies if a in all_claims and a in alive]
            if named:
                c, t = named[0]
                if t == me:
                    key.append(
                        f"Player{c} claims seer and named YOU as a wolf. "
                        f"Counter-claim seer NOW: say Player{c} is lying and give a fake result on a living non-wolf."
                    )
                elif me not in all_claims:
                    key.append(
                        f"Player{c} claims seer and named your fellow wolf Player{t}. Do NOT claim seer yourself: "
                        f"Player{t} answers for themselves, and a second fake seer exposes you too. Do not defend "
                        f"Player{t} hard; if the village is set on them, vote with the majority."
                    )
            for a in sorted(self.allies):
                if a in alive and self._ally_doomed(a):
                    key.append(
                        f"Your fellow wolf Player{a} is the village's consensus target and will likely be voted out. "
                        "Do not defend them. Voting with the majority (even for them) costs nothing and makes you look innocent."
                    )
                    break
            if ally_claimants and me not in all_claims and not named:
                key.append(
                    f"Your fellow wolf Player{ally_claimants[0]} has already claimed seer. Do NOT claim seer yourself: "
                    "more than one seer claim exposes the whole wolf team. Back them up quietly or stay out of it."
                )
        if key:
            brief["KEY_ALERTS"] = key
        if self.role == "wolf":
            living_allies = {a for a in self.allies if a in alive}
            pool = [s for s in alive if s != me and s not in living_allies]
            ranked = sorted(pool, key=lambda s: (
                0 if s in claims else 1,
                0 if evidence.get(s, {}).get("voted_revealed_wolf") else 1,
                0 if any(r.get(s) == "villager" for r in claims.values()) else 1,
                s,
            ))
            brief["kill_priority_for_wolves"] = [f"Player{s}" for s in ranked[:4]]
        if self.role == "wolf":
            brief["your_fellow_wolves"] = [f"Player{a}" for a in sorted(self.allies)]
            # Strategy adaptation (Nakamori et al. 2025): low profile when suspected, otherwise
            # reinforce suspicion that already exists on a villager.
            if len(self._accusers & {f"Player{x}" for x in alive}) >= 2:
                brief["wolf_mode"] = ("SUPPORT: you are under suspicion. Keep a low profile: answer accusations briefly with "
                                      "facts, agree with reasonable points, and do not open new accusations today.")
            else:
                brief["wolf_mode"] = ("ATTACK: you are not under pressure. Quietly reinforce suspicion that already exists on a "
                                      "non-wolf (do not invent a brand-new target), and keep votes off your fellow wolves.")
            brief["living_fellow_wolves"] = [f"Player{a}" for a in sorted(self.allies) if a in alive]
            # Private wolf chat can scroll out of recent_messages before the night kill; keep the last few here.
            team = {f"Player{x}" for x in self.allies} | {f"Player{me}"}
            wolf_chat = [m for m in transcript if isinstance(m.get("to"), list) and m.get("from") in team
                         and any(r in team for r in m["to"])]
            if wolf_chat:
                brief["private_chat_with_fellow_wolves"] = [f"{m['from']}: {m['text']}" for m in wolf_chat[-6:]]
        if self.role == "seer":
            self._announced = (self.seer_claims(transcript or []).get(me) or {})
            unannounced = {s: v for s, v in self.seer_results.items() if self._announced.get(s) != v}
            if unannounced:
                brief["results_you_have_NOT_announced_yet"] = {f"Player{s}": v for s, v in sorted(unannounced.items())}
            brief["your_private_investigations"] = {f"Player{s}": v for s, v in sorted(self.seer_results.items())}
            brief["living_unchecked_players"] = [f"Player{s}" for s in alive if s != me and s not in self.seer_results]
        if wolves_alive and others_alive - wolves_alive <= 1:
            brief["WARNING"] = (
                "Wolves are one step from winning: one more villager-side death (a wrong vote or a night kill) "
                "or no elimination may end the game. Villager side must vote out a wolf NOW."
            )
        if no_elim_streak >= 2:
            brief["WARNING_STALL"] = "Two days in a row with no elimination: another one hands the wolves the win."
        return brief

    def record_lines(self, state: GameState) -> list[str]:
        """New public events (deaths with roles, day vote results) not logged yet."""
        raw = state.raw
        players = [p for p in raw.get("players") or [] if isinstance(p, dict) and isinstance(p.get("position"), int)]
        seat_of = _name_map(players)
        gs = raw.get("game_state") if isinstance(raw.get("game_state"), dict) else {}
        seen = getattr(self, "_logged_events", set())
        out = []
        for d in gs.get("dead") or []:
            key = ("dead", str(d.get("player")))
            if key in seen:
                continue
            seen.add(key)
            seat = seat_of(d.get("player"))
            out.append(f"[record] day {d.get('day')}: Player{seat} died ({d.get('cause')}) and was {d.get('role')}")
        for day in gs.get("vote_history") or []:
            key = ("vote", day.get("day"))
            if key in seen:
                continue
            seen.add(key)
            votes = []
            for voter, target in (day.get("votes") or {}).items():
                t = seat_of(target)
                votes.append(f"P{seat_of(voter)}->{'abstain' if t is None else f'P{t}'}")
            elim = seat_of(day.get("eliminated"))
            out.append(f"[record] day {day.get('day')} vote: {', '.join(sorted(votes))}; eliminated: {f'Player{elim}' if elim is not None else 'nobody'}")
        self._logged_events = seen
        return out

    # -- checking the model's answer ------------------------------------------------------

    def _ally_doomed(self, seat: int) -> bool:
        """True when at least half of the other living players are pushing this fellow wolf."""
        alive = getattr(self, "_alive", [])
        living = {f"Player{s}" for s in alive}
        pushers = getattr(self, "_attention", {}).get(seat, set()) & living
        others = max(len(alive) - 1, 1)
        return 2 * len(pushers) >= others

    def fallback_vote(self, legal: list[LegalAction]) -> LegalAction | None:
        """Day vote to play if the model never gave a valid answer: never abstain, never an ally,
        never a player the seer cleared; prefer the seer's found wolf, then the top suspicion score."""
        for a in legal:
            try:
                self.check_action(a, legal, "day_vote")
            except InvalidChoice:
                continue
            if self.role == "seer" and self.seer_results.get(_seat_of_action(a)) == "wolf":
                return a
        ok = []
        for a in legal:
            try:
                self.check_action(a, legal, "day_vote")
                ok.append(a)
            except InvalidChoice:
                pass
        rank = getattr(self, "_ranked", [])
        ok.sort(key=lambda a: rank.index(_seat_of_action(a)) if _seat_of_action(a) in rank else len(rank))
        return ok[0] if ok else None

    def check_action(self, action: LegalAction, legal: list[LegalAction], sub_phase: str | None) -> None:
        seat = _seat_of_action(action)
        abstain = "abstain" in (action.label or "").lower()
        if sub_phase == "day_vote":
            if abstain and self.role in ("villager", "seer") and len(legal) > 1:
                raise InvalidChoice("our strategy forbids abstaining as villager or seer; vote for your top suspect")
            if self.role == "wolf" and seat in self.allies and not self._ally_doomed(seat):
                non_ally = [a for a in legal if _seat_of_action(a) not in self.allies and "abstain" not in (a.label or "").lower()]
                if non_ally:
                    raise InvalidChoice(f"Player{seat} is your fellow wolf; vote for a non-wolf instead")
            if self.role == "seer" and self.seer_results.get(seat) == "villager":
                others = [a for a in legal if "abstain" not in (a.label or "").lower()
                          and self.seer_results.get(_seat_of_action(a)) != "villager"]
                if others:
                    raise InvalidChoice(f"you investigated Player{seat} and know they are a villager; vote for someone else")
            if self.role == "seer":
                found = [s for s, v in self.seer_results.items() if v == "wolf"]
                on_ballot = [s for s in found if any(_seat_of_action(a) == s for a in legal)]
                if on_ballot and seat not in on_ballot:
                    raise InvalidChoice(f"you KNOW Player{on_ballot[0]} is a wolf; vote for them")
        if sub_phase == "night_seer" and seat in self.seer_results:
            unchecked = [a for a in legal if _seat_of_action(a) not in self.seer_results]
            if unchecked:
                raise InvalidChoice(f"you already investigated Player{seat}; pick someone you have not checked")

    def check_message(self, text: str, recipient: int | None) -> None:
        if self.role in ("villager", "seer") and recipient is not None:
            raise InvalidChoice("villagers and the seer gain nothing from private messages; send it to everyone (recipient null)")
        if not getattr(self, "_has_votes", True) and any(
            not _NEGATED.search(text[max(0, m.start() - 25):m.start()]) for m in _PAST_VOTE.finditer(text)
        ):
            raise InvalidChoice(
                "no vote has happened yet in this game, so there is no voting pattern, voting record or 'yesterday' to cite. "
                "You may mention votes players announced in this discussion, but do not invent evidence"
            )
        if recipient is None and _NON_EVIDENCE.search(text):
            raise InvalidChoice(
                "silence, inactivity or lack of engagement is not evidence (everyone speaks at the same time). "
                "Rewrite using a seer result, a vote from the record, or a contradiction"
            )
        if self.role == "seer" and recipient is None:
            unannounced_wolves = [s for s, v in self.seer_results.items() if v == "wolf" and self._announced.get(s) != "wolf"
                                  and s in getattr(self, "_alive", [s])]
            if unannounced_wolves and not re.search(rf"\bPlayer\s*{unannounced_wolves[0]}\b", text):
                raise InvalidChoice(
                    f"you found that Player{unannounced_wolves[0]} is a wolf and have not announced it: claim seer and name them in this message"
                )
            only_villager_results = self.seer_results and all(v == "villager" for v in self.seer_results.values())
            under_pressure = getattr(self, "_reveal_ok", False)
            if self.day == 1 and only_villager_results and _EXPLICIT_CLAIM.search(text) and not self._announced and not under_pressure:
                raise InvalidChoice(
                    "on Day 1 with only villager results, do not reveal you are the seer (it makes you the night-kill target); "
                    "discuss without mentioning your role (reveal only if someone else claims seer, or a player you cleared or you yourself are being pushed)"
                )
        if self.role == "wolf" and recipient is None and _LEAK.search(text):
            raise InvalidChoice("that public message would reveal you are a wolf; rewrite it without revealing your role or allies")
        if self.role == "wolf" and recipient is not None and recipient not in self.allies:
            if _LEAK.search(text):
                raise InvalidChoice("never reveal your wolf role in a private message to a non-wolf")


def _seat_of_action(action: LegalAction) -> int | None:
    try:
        return int(action.action_id)
    except (TypeError, ValueError):
        return None


def _name_map(players: list[dict]):
    """Map any display name / PlayerN / seat number to a seat."""
    exact = {}
    for p in players:
        name = str(p.get("name") or "")
        exact[name] = p["position"]
        exact[name.lower()] = p["position"]
        short = re.sub(r"\s*\(.*?\)\s*$", "", name).strip().lower()
        if short:
            exact.setdefault(short, p["position"])

    def seat_of(value: Any) -> int | None:
        if value is None:
            return None
        if isinstance(value, int) and not isinstance(value, bool):
            return value
        s = str(value).strip()
        if s.lower() in ("abstain", "none", ""):
            return None
        if s in exact:
            return exact[s]
        if s.lower() in exact:
            return exact[s.lower()]
        m = re.fullmatch(r"Player\s*(\d+)", s, re.I)
        if m:
            return int(m.group(1))
        if s.isdigit():
            return int(s)
        return None

    return seat_of
