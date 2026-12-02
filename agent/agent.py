"""Pokewolf: our LLM agent for the STATS 414 tournament (Pokémon VGC doubles draft + Werewolf).

Built on the starter's general LLM agent (examples/llm_agent.py), which handles the
platform contract, strict JSON answers, validation, one retry and safe fallbacks.
On top of it we add:

- Werewolf: a seat-numbered briefing computed from the official record (role,
  allies, seer results, deaths with roles, vote record, wolf counts, vote-based
  evidence), our strategy prompt (agent/prompts/werewolf_strategy.md), and rule
  checks that make the model re-answer if it breaks strategy (e.g. a wolf voting
  for its ally, a villager abstaining, a wolf leaking its role in public chat).
- Pokémon: type memory from Team Preview, per-option analysis (effectiveness vs
  each target, STAB, ally-hit warnings), a battle summary, our strategy prompt
  (agent/prompts/pokemon_strategy.md), and a clock budget that shrinks as the
  7-minute bank runs down.

Every decision is made by the LLM. Model and provider are set in .env:
LLM_PROVIDER=openai|anthropic, OPENAI_MODEL / ANTHROPIC_MODEL.

    python -m agent --check-tournament
    python -m agent --match            # Testing-page matches
    python -m agent --tournament       # tournament games
"""

from __future__ import annotations

import datetime as _dt
import os
from pathlib import Path

from dotenv import load_dotenv

import examples.llm_agent as base
from altruagent import TERMINATE_MESSAGING, DecisionContext, GameState, SendMessage
from examples.llm.base import Choice, InvalidChoice

from .pokemon_brain import PokemonBrain
from .providers import provider_from_env
from .werewolf_brain import WerewolfBrain

PROMPTS = Path(__file__).with_name("prompts")
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"

# Pokémon clocks: 55 s per decision, 420 s bank. Keep the average turn short.
POKEMON_TURN_SECONDS = 25.0
POKEMON_PREVIEW_SECONDS = 60.0
POKEMON_DRAFT_SECONDS = 10.0
POKEMON_REQUEST_SECONDS = 20.0

# Werewolf has no move clock.
WEREWOLF_ATTEMPTS = 3      # first answer + 2 retries when a rule check rejects an answer
VOTE_SAMPLES = 3           # self-consistency: ask for the day vote 3 times, play the majority


def _time_budget(state: GameState, context: DecisionContext) -> float | None:
    """Seconds the model may spend on this decision (None = no clock)."""
    if not (context.game_type or "").startswith("pokemon"):
        return None
    if state.phase == "draft":
        return POKEMON_DRAFT_SECONDS
    first = state.legal_actions[0].action_id if state.legal_actions else ""
    if first == "select_lineup":
        return POKEMON_PREVIEW_SECONDS
    obs = state.raw.get("observation")
    clock = obs.get("clock") if isinstance(obs, dict) else None
    bank = clock.get("bank_seconds_left") if isinstance(clock, dict) else None
    decision = clock.get("decision_seconds_left") if isinstance(clock, dict) else None
    budget = POKEMON_TURN_SECONDS
    if isinstance(bank, (int, float)):
        budget = min(budget, max(6.0, bank / 8))  # leave room for many more turns
    if isinstance(decision, (int, float)):
        budget = min(budget, max(4.0, decision - 8))
    return budget



def _make_logger():
    LOG_DIR.mkdir(exist_ok=True)
    path = LOG_DIR / f"agent-{_dt.date.today().isoformat()}.log"

    def log(line: str) -> None:
        print(line, flush=True)
        try:
            with path.open("a", encoding="utf-8") as fh:
                fh.write(f"{_dt.datetime.now().isoformat(timespec='seconds')} {line}\n")
        except OSError:
            pass

    return log


class PokewolfAgent(base.LLMAgent):
    def __init__(self, provider, *, werewolf_provider=None, **kwargs) -> None:
        kwargs.setdefault("log", _make_logger())
        super().__init__(provider, **kwargs)
        self._default_provider = provider
        self._werewolf_provider = werewolf_provider
        self._game = ""
        self._ww = WerewolfBrain()
        self._poke = PokemonBrain()
        self._ww_strategy = (PROMPTS / "werewolf_strategy.md").read_text(encoding="utf-8")
        self._poke_strategy = (PROMPTS / "pokemon_strategy.md").read_text(encoding="utf-8")
        self._seat_label = ""
        inner_log = self._log

        def log(line: str) -> None:  # tag every line with seat, role and day for later review
            inner_log(f"{self._seat_label} {line}" if self._seat_label else line)

        self._log = log

    def _ask(self, choice, state, context, *, counter):
        # The base agent reads its clock settings from module globals; swap in ours
        # for this call only (one match per process, so nothing else is affected).
        saved = base._time_budget, base.POKEMON_REQUEST_SECONDS, base.MAX_ATTEMPTS
        base._time_budget, base.POKEMON_REQUEST_SECONDS = _time_budget, POKEMON_REQUEST_SECONDS
        if self._game == "werewolf":
            base.MAX_ATTEMPTS = WEREWOLF_ATTEMPTS  # no clock: give rule violations more chances
        try:
            return super()._ask(choice, state, context, counter=counter)
        finally:
            base._time_budget, base.POKEMON_REQUEST_SECONDS, base.MAX_ATTEMPTS = saved

    # -- moves ----------------------------------------------------------------------

    def choose_action(self, state: GameState, context: DecisionContext):
        self._note_game(state, context)
        gs = state.raw.get("game_state") if isinstance(state.raw.get("game_state"), dict) else {}
        if self._game == "werewolf" and gs.get("phase") == "day_vote" and VOTE_SAMPLES > 1:
            return self._majority_vote(state, context)
        return super().choose_action(state, context)

    def _majority_vote(self, state: GameState, context: DecisionContext):
        """Self-consistency: sample the vote several times and play the most common answer."""
        self._remember(state)
        picks, summaries = [], {}
        for _ in range(VOTE_SAMPLES):
            choice = self._action_choice(state)
            value, answer = self._ask(choice, state, context, counter="decision_calls")
            if value is None:
                continue
            picks.append(value.action_id)
            summaries.setdefault(value.action_id, (value, str(answer.get("reasoning_summary") or "").strip()))
        if not picks:
            fallback = self._ww.fallback_vote(list(state.legal_actions)) or self._action_choice(state).fallback()
            self._log("[llm] vote: FALLBACK to a default legal action (no valid model answer)")
            return base.WithReasoning(fallback, "Fallback: no valid model answer.")
        winner = max(set(picks), key=lambda a: (picks.count(a), -picks.index(a)))
        value, summary = summaries[winner]
        tally = ", ".join(f"Player{a}" if a.isdigit() else a for a in picks)
        self._log(f"[llm] vote samples [{tally}] -> {value.label}: {summary[:base.REASONING_CHAR_LIMIT]}")
        return base.WithReasoning(value, summary[:base.REASONING_CHAR_LIMIT])

    def _note_game(self, state: GameState, context: DecisionContext) -> None:
        self._game = context.game_type or ""
        # Optional separate model for Werewolf (WEREWOLF_MODEL in .env): no clock there.
        if self._game == "werewolf" and self._werewolf_provider is not None:
            self._provider = self._werewolf_provider
            self._provider_takes_timeout = base._accepts_timeout(self._provider)
        if self._game == "werewolf":
            new_results = self._ww.observe(state)
            gs = state.raw.get("game_state") if isinstance(state.raw.get("game_state"), dict) else {}
            self._seat_label = f"[P{state.raw.get('your_position')} {self._ww.role or '?'} day{gs.get('day')}]"
            for result in new_results:
                self._log(f"[seer private result] {result}")
            for line in self._ww.record_lines(state):
                self._log(line)
            allies = sorted(self._ww.allies)
            if self._ww.role == "wolf" and allies and not getattr(self, "_logged_allies", False):
                self._log(f"[wolf] fellow wolves: {', '.join(f'Player{a}' for a in allies)}")
                self._logged_allies = True
        elif self._game.startswith("pokemon"):
            self._poke.observe(state)

    def _action_choice(self, state: GameState) -> Choice:
        choice = super()._action_choice(state)
        if self._game == "werewolf":
            return self._werewolf_choice(choice, state)
        if self._game.startswith("pokemon"):
            return self._pokemon_choice(choice, state)
        return choice

    def _werewolf_choice(self, choice: Choice, state: GameState) -> Choice:
        brief = self._ww.briefing(state, self._transcript)
        sub_phase = brief.get("sub_phase")
        meaning = {
            "night_wolf": "Choose a player to KILL tonight (you are a wolf).",
            "night_seer": "Choose a player to INVESTIGATE tonight (you are the seer).",
            "day_vote": "Vote to ELIMINATE a player (or abstain, which our strategy forbids for villagers/seer).",
        }.get(sub_phase, "Choose an action.")
        choice.prompt = {
            "KEY_ALERTS": brief.get("KEY_ALERTS") or [],
            "what_this_decision_is": meaning,
            "briefing": brief,
            "strategy": self._ww_strategy,
            **choice.prompt,
        }
        original_build, legal = choice.build, list(state.legal_actions)

        def build(answer: dict):
            action = original_build(answer)
            self._ww.check_action(action, legal, sub_phase)
            return action

        choice.build = build
        return choice

    def _pokemon_choice(self, choice: Choice, state: GameState) -> Choice:
        obs = state.raw.get("observation") if isinstance(state.raw.get("observation"), dict) else {}
        extra: dict = {"strategy": self._poke_strategy}
        if choice.kind == "choose_action" and state.phase == "draft":
            extra["draft_view"] = {
                "picks_remaining": obs.get("picks_remaining"),
                "rosters_so_far": obs.get("rosters"),
                "available_cards": [
                    {k: c.get(k) for k in ("card_id", "species", "item", "ability", "moves")}
                    for c in obs.get("available_cards") or [] if isinstance(c, dict)
                ],
                "note": "Your own roster is the one keyed by your agent id in rosters_so_far.",
            }
        elif choice.kind == "select_lineup":
            extra["team_preview_facts"] = self._poke.team_preview_facts(state)
        elif choice.kind == "doubles_turn":
            extra["battle_summary"] = self._poke.battle_summary(state)
            template = state.legal_actions[0].input.get("action") or {}
            slots = sorted(template.get("slots") or [], key=lambda s: s.get("slot", 0))
            for shown, slot in zip(choice.prompt.get("slots") or [], slots):
                active = slot.get("active")
                user = active.get("species") if isinstance(active, dict) else active
                for shown_opt, opt in zip(shown.get("options") or [], slot.get("options") or []):
                    annotated = self._poke.annotate_option(opt, user)
                    for key in ("analysis", "switch_in_types"):
                        if key in annotated:
                            shown_opt[key] = annotated[key]
        choice.prompt = {**extra, **choice.prompt}
        return choice

    # -- messaging ---------------------------------------------------------------------

    def choose_message(self, state: GameState, context: DecisionContext):
        self._note_game(state, context)
        self._remember(state)
        if state.state_version != self._round:
            self._round, self._round_requests, self._round_ended = state.state_version, 0, False
        if self._round_ended or self._round_requests >= base.MESSAGE_REQUESTS_PER_ROUND:
            self._round_ended = True
            return TERMINATE_MESSAGING
        self._round_requests += 1

        choice = base._message_choice(state, requests_left=base.MESSAGE_REQUESTS_PER_ROUND - self._round_requests)
        if self._game == "werewolf":
            brief = self._ww.briefing(state, self._transcript)
            choice.prompt = {
                "KEY_ALERTS": brief.get("KEY_ALERTS") or [],
                "briefing": brief,
                "strategy": self._ww_strategy,
                **choice.prompt,
            }
            original_build = choice.build

            def build(answer: dict):
                value = original_build(answer)
                if isinstance(value, SendMessage):
                    self._ww.check_message(value.content, value.recipients[0] if value.recipients else None)
                return value

            choice.build = build

        value, _ = self._ask(choice, state, context, counter="message_calls")
        if value is None:
            self._log("[llm] message: FALLBACK to ending the discussion round")
            value = TERMINATE_MESSAGING
        if value is TERMINATE_MESSAGING:
            self._round_ended = True
            self._log("[llm] message: ended the discussion round")
        else:
            to = f"Player{value.recipients[0]}" if value.recipients else "everyone"
            self._log(f"[llm] message to {to}: {value.content}")
        return value


def create_agent() -> PokewolfAgent:
    load_dotenv()
    ww_model = (os.environ.get("WEREWOLF_MODEL") or "").strip()
    return PokewolfAgent(provider_from_env(), werewolf_provider=provider_from_env(ww_model) if ww_model else None)
