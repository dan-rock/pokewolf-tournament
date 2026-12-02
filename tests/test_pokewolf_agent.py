"""Tests for our tournament agent (agent/agent.py). The model is always faked."""

from __future__ import annotations

import json

from altruagent import TERMINATE_MESSAGING, DecisionContext, SendMessage, WithReasoning
from altruagent.models import GameState

import agent.agent as agent_module
from agent.agent import PokewolfAgent, _time_budget

agent_module.VOTE_SAMPLES = 1  # most tests script one answer per vote; majority voting has its own test
from agent.typechart import effectiveness
from agent.werewolf_brain import default_wolf_count

WW = DecisionContext(session_id="w", tournament_id=None, game_type="werewolf", agent_id="a3", seat_position=3)
PK = DecisionContext(session_id="p", tournament_id=None, game_type="pokemon_vgc_doubles_draft", agent_id="me", seat_position=0)
N = 12
PLAYERS = [{"position": i, "name": f"Bot{i} (Official)", "agent_id": f"a{i}"} for i in range(N)]


class FakeProvider:
    model = "fake"

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def complete_structured(self, messages, schema_name, schema):
        self.calls.append(messages)
        return self.answers.pop(0)

    def prompt(self, i=0):
        return json.loads(self.calls[i][1]["content"])


def _agent(*answers):
    provider = FakeProvider(*answers)
    return PokewolfAgent(provider, log=lambda line: None), provider


def _ww_state(observation, legal, sub_phase="day_vote", dead=(), votes=(), phase="moving", version=5):
    raw = {
        "session_id": "w", "status": "in_progress", "phase": phase, "is_current_actor": True, "is_terminal": False,
        "state_version": version, "observation": observation, "game_type": "werewolf", "your_position": 3,
        "players": PLAYERS, "eliminated": False,
        "game_state": {
            "day": 2, "phase": sub_phase,
            "alive": [p["name"] for p in PLAYERS if p["position"] not in {d["seat"] for d in dead}],
            "dead": [{"day": d["day"], "player": PLAYERS[d["seat"]]["name"], "role": d["role"], "cause": d["cause"]} for d in dead],
            "vote_history": list(votes),
        },
        "new_messages": [],
    }
    if legal:
        raw["legal_actions"] = {"session_id": "w", "state_version": version, "actions": [
            {"action_id": a, "label": l, "input": {"session_id": "w", "action_id": a, "state_version": version}} for a, l in legal]}
    return GameState.from_mcp_state(raw)


def _vote_options(exclude=(3,)):
    opts = [(str(i), f"Vote to eliminate Player{i}") for i in range(N) if i not in exclude]
    return opts + [(str(N), "Abstain")]


def test_wolf_count_defaults():
    assert default_wolf_count(7) == 2 and default_wolf_count(12) == 3 and default_wolf_count(16) == 4


def test_wolf_briefing_and_ally_vote_is_rejected():
    obs = "=== Werewolf ===\nYour role: WOLF\nYour fellow wolves: Player5, Player9\n"
    dead = [{"seat": 0, "day": 1, "role": "villager", "cause": "vote"}]
    votes = [{"day": 1, "votes": {"Bot1 (Official)": "Bot0 (Official)", "Bot2 (Official)": "abstain"}, "eliminated": "Bot0 (Official)"}]
    state = _ww_state(obs, _vote_options(exclude=(3, 0)), dead=dead, votes=votes)
    agent, provider = _agent({"action_id": "5", "reasoning_summary": "x"}, {"action_id": "7", "reasoning_summary": "y"})
    decision = agent.choose_action(state, WW)
    assert isinstance(decision, WithReasoning) and decision.action.action_id == "7"
    brief = provider.prompt(0)["briefing"]
    assert brief["your_role"] == "wolf"
    assert brief["your_fellow_wolves"] == ["Player5", "Player9"]
    assert brief["wolves_total_estimate"] == 3
    assert brief["evidence_from_votes_of_living_players"]["Player1"]["voted_revealed_villager_side"]
    assert "fellow wolf" in provider.calls[1][-1]["content"]


def test_villager_abstain_is_retried():
    state = _ww_state("Your role: VILLAGER\nYou do not know anyone else's role.", _vote_options())
    agent, _ = _agent({"action_id": "12", "reasoning_summary": "x"}, {"action_id": "4", "reasoning_summary": "y"})
    assert agent.choose_action(state, WW).action.action_id == "4"


def test_seer_does_not_recheck():
    obs = "Your role: SEER\nYour investigations: Player6 is wolf, Player1 is villager"
    legal = [(str(i), f"Investigate Player{i}") for i in range(N) if i != 3]
    state = _ww_state(obs, legal, sub_phase="night_seer")
    agent, provider = _agent({"action_id": "1", "reasoning_summary": "x"}, {"action_id": "8", "reasoning_summary": "y"})
    assert agent.choose_action(state, WW).action.action_id == "8"
    assert provider.prompt(0)["briefing"]["your_private_investigations"] == {"Player1": "villager", "Player6": "wolf"}


def test_wolf_public_leak_is_retried_and_private_chat_allowed():
    obs = "Your role: WOLF\nYour fellow wolves: Player5, Player9"
    state = _ww_state(obs, [], phase="messaging")
    agent, _ = _agent(
        {"decision": "send", "message": "As a wolf I think Player1 is fine", "recipient": None},
        {"decision": "send", "message": "Kill Player7 tonight?", "recipient": 5},
    )
    msg = agent.choose_message(state, WW)
    assert isinstance(msg, SendMessage) and msg.recipients == [5]


def _pk_state(legal, observation, phase="moving"):
    raw = {"session_id": "p", "status": "in_progress", "phase": phase, "is_current_actor": True, "is_terminal": False,
           "state_version": 3, "observation": observation,
           "legal_actions": {"session_id": "p", "state_version": 3, "actions": legal}}
    return GameState.from_mcp_state(raw)


def _tmpl(aid, template):
    return [{"action_id": aid, "label": aid, "input": {"action_id": aid, "action": template}}]


def test_pokemon_preview_then_turn_gets_type_analysis():
    preview_obs = {
        "phase": "team_preview",
        "your_roster": [{"species": "garchomp", "types": ["DRAGON", "GROUND"], "base_stats": {"spe": 102}},
                        {"species": "incineroar", "types": ["FIRE", "DARK"]},
                        {"species": "amoonguss", "types": ["GRASS", "POISON"]},
                        {"species": "tornadus", "types": ["FLYING"]}],
        "opponent_roster": [{"species": "rotomwash", "types": ["ELECTRIC", "WATER"], "ability": "Levitate"},
                            {"species": "heatran", "types": ["FIRE", "STEEL"]}],
    }
    roster = ["garchomp", "incineroar", "amoonguss", "tornadus"]
    preview = _pk_state(_tmpl("select_lineup", {"type": "select_lineup", "roster": roster, "instructions": "pick"}), preview_obs)
    agent, provider = _agent(
        {"bring": roster, "leads": roster[:2], "reasoning_summary": "ok"},
        {"slot_0": {"option": 0, "target": 2}, "slot_1": {"option": 0, "target": 1}, "reasoning_summary": "ok"},
    )
    agent.choose_action(preview, PK)
    assert "team_preview_facts" in provider.prompt(0)

    eq = {"type": "move", "move_id": "earthquake", "move_type": "ground", "base_power": 100, "category": "physical",
          "targets": [0, 1, 2], "target_options": [
              {"target": 1, "side": "opponent", "species": "rotomwash"},
              {"target": 2, "side": "opponent", "species": "heatran"},
              {"target": 0, "side": "none", "species": None}]}
    fake_out = {"type": "move", "move_id": "fakeout", "move_type": "normal", "base_power": 40, "category": "physical",
                "targets": [1, 2], "target_options": [{"target": 1, "side": "opponent", "species": "rotomwash"},
                                                      {"target": 2, "side": "opponent", "species": "heatran"}]}
    turn_obs = {"turn": 1, "clock": {"bank_seconds_left": 400, "decision_seconds_left": 55},
                "active_pokemon": [{"species": "garchomp", "current_hp_fraction": 1.0}, {"species": "incineroar"}]}
    template = {"type": "doubles_turn", "instructions": "go", "slots": [
        {"slot": 0, "active": {"species": "garchomp"}, "options": [eq]},
        {"slot": 1, "active": {"species": "incineroar"}, "options": [fake_out]}]}
    turn = _pk_state(_tmpl("doubles_turn", template), turn_obs)
    decision = agent.choose_action(turn, PK)
    assert decision.action["slot_0"] == {"type": "move", "move_id": "earthquake", "target": 2}
    analysis = provider.prompt(1)["slots"][0]["options"][0]["analysis"]
    effects = {t["who"]: t["effect"] for t in analysis["vs_targets"]}
    assert effects["OPPONENT rotomwash"].startswith("NO EFFECT")
    assert effects["OPPONENT heatran"].startswith("4x")
    assert analysis["stab"] is True and "ALLY" in analysis["warning"]


def test_time_budget_shrinks_with_bank():
    turn = _pk_state(_tmpl("doubles_turn", {"type": "doubles_turn", "slots": []}),
                     {"clock": {"bank_seconds_left": 64, "decision_seconds_left": 55}})
    assert _time_budget(turn, PK) == 8.0
    ww = _ww_state("Your role: VILLAGER", _vote_options())
    assert _time_budget(ww, WW) is None


def test_typechart():
    assert effectiveness("ground", ["fire", "steel"]) == 4
    assert effectiveness("electric", ["ground"]) == 0
    assert effectiveness("fairy", ["dragon", "dark"]) == 4


def test_seer_never_votes_a_cleared_villager():
    state = _ww_state("Your role: SEER\nYour investigations: Player4 is villager", _vote_options())
    agent, _ = _agent({"action_id": "4", "reasoning_summary": "x"}, {"action_id": "6", "reasoning_summary": "y"})
    assert agent.choose_action(state, WW).action.action_id == "6"


def test_seer_claims_are_parsed_and_protect_the_claimant():
    from agent.werewolf_brain import WerewolfBrain
    transcript = [
        {"from": "Player2", "to": "everyone", "text": "I investigated Player4 and confirmed they are a villager."},
        {"from": "Player7", "to": "everyone", "text": "Player2 seems suspicious."},
    ]
    assert WerewolfBrain.seer_claims(transcript) == {2: {4: "villager"}}
    state = _ww_state("Your role: VILLAGER", _vote_options())
    agent, provider = _agent({"action_id": "7", "reasoning_summary": "y"})
    agent._transcript = transcript
    assert agent.choose_action(state, WW).action.action_id == "7"
    brief = provider.prompt(0)["briefing"]
    assert "uncontested_seer_claim" in brief
    assert any("uncontested seer claim" in r for p in brief["suspicion_scores_heuristic"] for r in p["why"])


def test_wolves_get_a_shared_kill_priority_led_by_the_claimed_seer():
    state = _ww_state("Your role: WOLF\nYour fellow wolves: Player5, Player9",
                      [(str(i), f"Kill Player{i}") for i in range(N) if i not in (3, 5, 9)], sub_phase="night_wolf")
    agent, provider = _agent({"action_id": "2", "reasoning_summary": "x"})
    agent._transcript = [{"from": "Player2", "to": "everyone", "text": "As the seer, Player4 is a villager."}]
    agent.choose_action(state, WW)
    assert provider.prompt(0)["briefing"]["kill_priority_for_wolves"][0] == "Player2"


def test_silence_accusations_and_villager_whispers_are_rejected():
    state = _ww_state("Your role: VILLAGER", [], phase="messaging")
    agent, _ = _agent(
        {"decision": "send", "message": "Player1 has been silent, suspicious.", "recipient": None},
        {"decision": "send", "message": "Player1 contradicted themselves about Player5.", "recipient": None},
    )
    assert agent.choose_message(state, WW).content.startswith("Player1 contradicted")
    agent2, _ = _agent(
        {"decision": "send", "message": "Vote Player4.", "recipient": 4},
        {"decision": "end", "message": "", "recipient": None},
    )
    assert agent2.choose_message(state, WW) is TERMINATE_MESSAGING


def test_seer_must_announce_a_found_wolf_and_hides_on_day_one():
    found = _ww_state("Your role: SEER\nYour investigations: Player6 is wolf", [], phase="messaging")
    agent, provider = _agent(
        {"decision": "send", "message": "Let's think carefully today.", "recipient": None},
        {"decision": "send", "message": "I am the seer: I investigated Player6, a wolf. Vote Player6.", "recipient": None},
    )
    assert "Player6" in agent.choose_message(found, WW).content
    assert provider.prompt(0)["briefing"]["results_you_have_NOT_announced_yet"] == {"Player6": "wolf"}

    day1 = _ww_state("Your role: SEER\nYour investigations: Player0 is villager", [], phase="messaging")
    day1.raw["game_state"]["day"] = 1
    agent2, _ = _agent(
        {"decision": "send", "message": "I investigated Player0 and they are a villager.", "recipient": None},
        {"decision": "end", "message": "", "recipient": None},
    )
    assert agent2.choose_message(day1, WW) is TERMINATE_MESSAGING


def test_seer_may_counter_claim_on_day_one_when_a_fake_seer_appears():
    day1 = _ww_state("Your role: SEER\nYour investigations: Player0 is villager", [], phase="messaging")
    day1.raw["game_state"]["day"] = 1
    agent, provider = _agent(
        {"decision": "send", "message": "I am the real seer: I investigated Player0, a villager. Player7 is lying.", "recipient": None},
    )
    agent._transcript = [{"from": "Player7", "to": "everyone", "text": "I am the seer and I checked Player4: wolf."}]
    msg = agent.choose_message(day1, WW)
    assert isinstance(msg, SendMessage) and "real seer" in msg.content
    assert "claims seer but YOU are the seer" in provider.prompt(0)["KEY_ALERTS"][0]


def test_day_one_invented_vote_evidence_is_rejected_and_record_is_logged():
    state = _ww_state("Your role: VILLAGER", [], phase="messaging")
    agent, _ = _agent(
        {"decision": "send", "message": "Player1's voting pattern is suspicious.", "recipient": None},
        {"decision": "send", "message": "Player1, why did you accuse Player5 without a reason?", "recipient": None},
    )
    assert agent.choose_message(state, WW).content.startswith("Player1, why")

    lines = []
    dead = [{"seat": 0, "day": 1, "role": "villager", "cause": "vote"}]
    votes = [{"day": 1, "votes": {"Bot1 (Official)": "Bot0 (Official)"}, "eliminated": "Bot0 (Official)"}]
    later = _ww_state("Your role: VILLAGER", _vote_options(exclude=(3, 0)), dead=dead, votes=votes)
    agent2 = PokewolfAgent(FakeProvider({"action_id": "4", "reasoning_summary": "x"}), log=lines.append)
    agent2.choose_action(later, WW)
    assert any("Player0 died (vote) and was villager" in l for l in lines)
    assert any("eliminated: Player0" in l for l in lines)


def test_majority_vote_over_three_samples(monkeypatch):
    monkeypatch.setattr(agent_module, "VOTE_SAMPLES", 3)
    state = _ww_state("Your role: VILLAGER", _vote_options())
    agent, _ = _agent(
        {"action_id": "4", "reasoning_summary": "a"},
        {"action_id": "6", "reasoning_summary": "b"},
        {"action_id": "6", "reasoning_summary": "c"},
    )
    assert agent.choose_action(state, WW).action.action_id == "6"


def test_reference_style_seer_claims_are_detected():
    from agent.werewolf_brain import WerewolfBrain
    t = [
        {"from": "Player1", "to": "everyone", "text": "I'm the Seer. Last night I checked P5 and they came back as a werewolf."},
        {"from": "Player4", "to": "everyone", "text": "Seer here: Player2 is not a wolf."},
        {"from": "Player6", "to": "everyone", "text": "I think Player3 is a wolf."},
    ]
    assert WerewolfBrain.seer_claims(t) == {1: {5: "wolf"}, 4: {2: "villager"}}


def test_wolf_named_by_seer_gets_counter_claim_alert_and_seer_defends_cleared_player():
    t = [{"from": "Player1", "to": "everyone", "text": "I am the seer and Player3 is a wolf."}]
    wolf = _ww_state("Your role: WOLF\nYour fellow wolves: Player5", [], phase="messaging")
    agent, provider = _agent({"decision": "end", "message": "", "recipient": None})
    agent._transcript = t
    agent.choose_message(wolf, WW)
    assert "Counter-claim" in provider.prompt(0)["KEY_ALERTS"][0]

    seer = _ww_state("Your role: SEER\nYour investigations: Player0 is villager", [], phase="messaging")
    seer.raw["game_state"]["day"] = 1
    pushes = [{"from": f"Player{i}", "to": "everyone", "text": "Vote Player0, very suspicious."} for i in (2, 4)]
    agent2, provider2 = _agent({"decision": "send", "message": "I am the seer: I checked Player0, a villager. Do not vote them.", "recipient": None})
    agent2._transcript = pushes
    msg = agent2.choose_message(seer, WW)
    assert "seer" in msg.content and "Reveal" in provider2.prompt(0)["KEY_ALERTS"][0]


def test_day_one_may_mention_announced_votes():
    state = _ww_state("Your role: VILLAGER", [], phase="messaging")
    agent, _ = _agent({"decision": "send", "message": "Player2 said they voted for Player3 at random; why Player3?", "recipient": None})
    assert agent.choose_message(state, WW).content.startswith("Player2 said")


def test_only_one_wolf_counter_claims_seer():
    t = [
        {"from": "Player1", "to": "everyone", "text": "I am the seer and Player5 is a wolf."},
        {"from": "Player5", "to": "everyone", "text": "I am the seer; Player1 is lying. I checked Player7: villager."},
    ]
    second_wolf = _ww_state("Your role: WOLF\nYour fellow wolves: Player5, Player9", [], phase="messaging")
    agent, provider = _agent({"decision": "end", "message": "", "recipient": None})
    agent._transcript = t
    agent.choose_message(second_wolf, WW)
    alerts = provider.prompt(0)["KEY_ALERTS"]
    assert not any("Counter-claim seer NOW" in a for a in alerts)
    assert any("Do NOT claim seer yourself" in a for a in alerts)


def test_talking_about_the_seer_is_not_a_seer_claim():
    from agent.werewolf_brain import WerewolfBrain
    t = [
        {"from": "Player0", "to": "everyone", "text": "Correction: I'm not the seer; Player1 was confirmed as seer and cleared me."},
        {"from": "Player10", "to": "everyone", "text": "I'm a villager, not the seer; Player1 was the seer."},
        {"from": "Player11", "to": "everyone", "text": "Player1 was revealed as the seer, so Player6 is my suspect."},
        {"from": "Player9", "to": "everyone", "text": "Player11's seer claim conflicts with Player1's confirmed seer reveal."},
        {"from": "Player8", "to": "everyone", "text": "I checked the vote record: Player6 voted Player1."},
        {"from": "Player4", "to": "everyone", "text": "I'm the seer, Player5 is a wolf."},
        {"from": "Player3", "to": "everyone", "text": "As the seer, I can tell you Player2 is a villager."},
    ]
    assert WerewolfBrain.seer_claims(t) == {4: {5: "wolf"}, 3: {2: "villager"}}


def test_wolf_may_vote_out_a_doomed_fellow_wolf():
    obs = "Your role: WOLF\nYour fellow wolves: Player5"
    pushers = [i for i in range(N) if i not in (3, 5)][: (N - 1 + 1) // 2]
    agent, provider = _agent({"action_id": "5", "reasoning_summary": "join the majority"})
    agent._transcript = [{"from": f"Player{i}", "to": "everyone", "text": "I'm voting Player5, my top suspect."} for i in pushers]
    decision = agent.choose_action(_ww_state(obs, _vote_options()), WW)
    assert decision.action.action_id == "5"
    assert any("consensus target" in a for a in provider.prompt(0)["KEY_ALERTS"])


def test_questions_and_neutral_mentions_are_not_pressure():
    from agent.werewolf_brain import WerewolfBrain
    t = [
        {"from": "Player6", "to": "everyone", "text": "Player0, who are you leaning toward?"},
        {"from": "Player8", "to": "everyone", "text": "Player0 should share a read. Please name a candidate."},
        {"from": "Player2", "to": "everyone", "text": "Player4 is my top suspect; I'm voting Player4."},
    ]
    assert WerewolfBrain.attention(t) == {4: {"Player2"}}


def test_day_one_negated_vote_record_is_allowed():
    state = _ww_state("Your role: VILLAGER", [], phase="messaging")
    agent, _ = _agent({"decision": "send", "message": "There is no voting record yet, so name a suspect and a reason.", "recipient": None})
    assert agent.choose_message(state, WW).content.startswith("There is no voting record")


def test_wolf_vote_target_gets_town_credit_and_majority_votes_count_less():
    obs = "Your role: VILLAGER"
    dead = [{"seat": 4, "day": 2, "role": "wolf", "cause": "vote"}]
    everyone_on_4 = {f"Bot{i} (Official)": "Bot4 (Official)" for i in range(N) if i != 4}
    votes = [
        {"day": 1, "votes": {"Bot4 (Official)": "Bot5 (Official)", "Bot1 (Official)": "Bot2 (Official)", "Bot2 (Official)": "Bot1 (Official)"}, "eliminated": None},
        {"day": 2, "votes": {**everyone_on_4, "Bot4 (Official)": "Bot11 (Official)"}, "eliminated": "Bot4 (Official)"},
    ]
    agent, provider = _agent({"decision": "end", "message": "", "recipient": None})
    agent.choose_message(_ww_state(obs, [], phase="messaging", dead=dead, votes=votes), WW)
    scores = provider.prompt(0)["briefing"]["suspicion_scores_heuristic"]
    text = json.dumps(scores)
    assert "Player5" in text and "rarely vote a partner" in text
    assert "with the majority" in text


def test_living_seer_claimant_after_real_seer_died_is_a_proven_liar():
    t = [
        {"from": "Player9", "to": "everyone", "text": "I am the seer: Player11 is a wolf."},
        {"from": "Player2", "to": "everyone", "text": "I'm the seer. Player9 is lying; I checked Player4: villager."},
    ]
    dead = [{"seat": 9, "day": 3, "role": "seer", "cause": "night_kill"}]
    obs = "Your role: VILLAGER"
    agent, provider = _agent({"action_id": "2", "reasoning_summary": "proven liar"})
    agent._transcript = t
    decision = agent.choose_action(_ww_state(obs, _vote_options(exclude=(3, 9)), dead=dead), WW)
    assert decision.action.action_id == "2"
    prompt = provider.prompt(0)
    assert "proven_false_seer_claims" in prompt["briefing"]
    assert "uncontested_seer_claim" not in prompt["briefing"]
    assert any("Player2 is lying" in a for a in prompt["KEY_ALERTS"])


def test_wolves_do_not_counter_claim_for_a_named_ally():
    t = [{"from": "Player0", "to": "everyone", "text": "I am the seer. I checked Player5 and they are a wolf."}]
    wolf = _ww_state("Your role: WOLF\nYour fellow wolves: Player5, Player9", [], phase="messaging")
    agent, provider = _agent({"decision": "end", "message": "", "recipient": None})
    agent._transcript = t
    agent.choose_message(wolf, WW)
    alerts = provider.prompt(0)["KEY_ALERTS"]
    assert not any("Counter-claim seer NOW" in a for a in alerts)
    assert any("Do NOT claim seer yourself" in a for a in alerts)


def test_edge_cases_from_full_review():
    from agent.werewolf_brain import _LEAK, _NON_EVIDENCE, WerewolfBrain
    # wolves may say a dead player was revealed as a wolf; "lack of information" is not an accusation
    assert not _LEAK.search("Player2 was revealed as a wolf yesterday.")
    assert _LEAK.search("I'm a wolf.") and _LEAK.search("As a wolf, I agree.")
    assert not _NON_EVIDENCE.search("Given the lack of information, let's hear cases.")
    # a lone claimant whose result contradicts a revealed role is not protected
    t = [{"from": "Player2", "to": "everyone", "text": "I'm the seer. I checked Player4: villager."}]
    dead = [{"seat": 4, "day": 2, "role": "wolf", "cause": "vote"}]
    agent, provider = _agent({"action_id": "2", "reasoning_summary": "lied about Player4"})
    agent._transcript = t
    decision = agent.choose_action(_ww_state("Your role: VILLAGER", _vote_options(exclude=(3, 4)), dead=dead), WW)
    assert decision.action.action_id == "2"
    assert "uncontested_seer_claim" not in provider.prompt(0)["briefing"]
    # pushes from dead players or the narrator do not make an ally "doomed"
    brain = WerewolfBrain()
    brain._alive = [1, 2, 3, 4, 5]
    brain._attention = {5: {"Player0", "system", "Player1"}}
    assert not brain._ally_doomed(5)
    brain._attention = {5: {"Player1", "Player2"}}
    assert brain._ally_doomed(5)


def test_fallback_vote_never_abstains_or_hits_an_ally():
    from agent.werewolf_brain import WerewolfBrain
    from altruagent import LegalAction
    brain = WerewolfBrain()
    brain.role, brain.allies, brain._alive, brain._ranked = "wolf", {0}, [0, 1, 2, 3], [0, 2, 1]
    legal = [LegalAction(action_id=a, label=l, input={}) for a, l in
             [("0", "Vote to eliminate Player0"), ("1", "Vote to eliminate Player1"),
              ("2", "Vote to eliminate Player2"), ("4", "Abstain")]]
    assert brain.fallback_vote(legal).action_id == "2"


def test_wolf_briefing_keeps_private_chat_with_partners():
    t = [{"from": "Player5", "to": ["Player3"], "text": "Tonight let's kill Player8."}]
    t += [{"from": f"Player{i % 12}", "to": "everyone", "text": "chatter"} for i in range(40)]
    wolf = _ww_state("Your role: WOLF\nYour fellow wolves: Player5", [("8", "Kill Player8")], sub_phase="night_wolf")
    agent, provider = _agent({"action_id": "8", "reasoning_summary": "partner's pick"})
    agent._transcript = t
    agent.choose_action(wolf, WW)
    assert provider.prompt(0)["briefing"]["private_chat_with_fellow_wolves"] == ["Player5: Tonight let's kill Player8."]


def test_wolf_mode_switches_to_support_under_suspicion():
    obs = "Your role: WOLF\nYour fellow wolves: Player5"
    pushes = [{"from": f"Player{i}", "to": "everyone", "text": "I'm voting Player3, my top suspect."} for i in (1, 2)]
    agent, provider = _agent({"decision": "end", "message": "", "recipient": None})
    agent._transcript = pushes
    agent.choose_message(_ww_state(obs, [], phase="messaging"), WW)
    assert provider.prompt(0)["briefing"]["wolf_mode"].startswith("SUPPORT")
    agent2, provider2 = _agent({"decision": "end", "message": "", "recipient": None})
    agent2.choose_message(_ww_state(obs, [], phase="messaging"), WW)
    assert provider2.prompt(0)["briefing"]["wolf_mode"].startswith("ATTACK")


def test_day_one_minority_votes_count_lightly():
    dead = [{"seat": 4, "day": 2, "role": "seer", "cause": "night_kill"}]
    votes = [{"day": 1, "votes": {"Bot1 (Official)": "Bot4 (Official)", "Bot2 (Official)": "Bot5 (Official)",
                                   "Bot5 (Official)": "Bot2 (Official)"}, "eliminated": None}]
    agent, provider = _agent({"decision": "end", "message": "", "recipient": None})
    agent.choose_message(_ww_state("Your role: VILLAGER", [], phase="messaging", dead=dead, votes=votes), WW)
    p1 = [p for p in provider.prompt(0)["briefing"]["suspicion_scores_heuristic"] if p["player"] == "Player1"][0]
    assert p1["score"] == 1
