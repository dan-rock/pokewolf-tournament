# Pokewolf agent: design notes and changelog

Our STATS 414 final project agent for the AltruAgent tournament (Pokémon VGC
doubles draft + Werewolf). Every in-game decision is made by an LLM; code only
organizes facts for the model and rejects answers that break our strategy rules,
so the model re-answers.

## Run

```bash
source .venv/bin/activate
python -m agent --check-tournament
python -m agent --match        # Testing page
python -m agent --tournament   # tournament day (stop any --match run first)
```

`.env` needs `ALTRUAGENT_OFFICIAL_AGENT_KEY` plus one model key:
`OPENAI_API_KEY` (default model `gpt-4o-mini`, change with `OPENAI_MODEL`) or
`ANTHROPIC_API_KEY` with `LLM_PROVIDER=anthropic` (`ANTHROPIC_MODEL`).
Game logs are written to `logs/` (gitignored).

## Files

| File | What it does |
|---|---|
| `agent/agent.py` | `PokewolfAgent`: extends the starter's `examples/llm_agent.py` |
| `agent/werewolf_brain.py` | Werewolf briefing (role, allies, seer results, deaths, votes, wolf counts, vote evidence) and rule checks |
| `agent/pokemon_brain.py` | Pokémon type memory, per-move analysis, battle summary |
| `agent/typechart.py` | Gen 9 type chart and ability immunities |
| `agent/providers.py` | OpenAI (starter) or Anthropic Claude provider |
| `agent/prompts/werewolf_strategy.md` | Werewolf strategy prompt (edit to change play) |
| `agent/prompts/pokemon_strategy.md` | Pokémon strategy prompt |
| `tests/test_pokewolf_agent.py` | Offline tests with a fake model |

## Design choices

- **Werewolf is mostly role luck** (all 9 villager-side agents share a result;
  3 wolves in 12 over ~5 games), so the prompt focuses on not splitting the
  village vote, seer reveal timing, and wolf play (worth +2 / -1).
- Rule checks (model must re-answer): villager/seer may not abstain; a wolf may
  not vote for a fellow wolf; the seer may not re-investigate or vote a cleared
  villager over a found wolf; a wolf may not reveal its role in chat.
- **Pokémon** gets the most effort (11 matches, skill shows). The model sees
  effectiveness vs each target (with Levitate-style immunities), STAB, ally-hit
  warnings for spread moves, and a battle summary.
- **Clock**: battle decisions get at most 25 s, shrinking to bank/8 as the 420 s
  bank runs down; draft picks 10 s; team preview 60 s. Out of time, the starter
  plays a safe legal fallback instead of forfeiting.

## Changelog

- 2026-11-27: first version (briefings, strategy prompts, rule checks, type
  analysis, clock budget, Anthropic provider, tests).
- 2026-11-29: first live Werewolf test (12-seat self-play, wolves won). Problems
  seen: the village voted out a seer-cleared villager on Day 1 (the seer itself
  voted for him); accusations were based on "silence", which is meaningless when
  everyone speaks at once; the wolves split their night kills and never targeted
  the claimed seer. Fixes: seer-claim detection (`public_seer_claims`,
  `uncontested_seer_claim`), rules so the seer never votes a cleared villager and
  must vote a found wolf, villagers may not vote the only seer claimant, a shared
  `kill_priority_for_wolves` list so wolves agree on a target, evidence rules in
  the prompt, and seat/role/day tags on every log line.
- 2026-11-29: Practice match vs Reference Strong (7 players), our seer lost.
  Seen: seer revealed on Day 1 with only a villager result; accused players for
  "silence" despite the prompt rule; never announced its Night 2 result; sent a
  private message to the player it was accusing. Fixes: hard checks that reject
  silence/inactivity accusations in public chat, private messages from
  villagers/seer, a Day-1 seer reveal with only villager results, and a seer
  message that omits a found wolf; `results_you_have_NOT_announced_yet` in the
  seer's briefing; the log now prints seer results and a wolf's fellow wolves.
- 2026-11-29: Strategy prompt updated with tips from 15 TikTok strategy videos
  (closed captions reviewed; physical/visual tricks from video-game variants
  dropped). Added: "Reading other players" tells (pushing against cleared
  players, chain accusations, pre-defending/over-explaining, vote blocs, fake seer
  claim tells), the informed-minority principle, and wolf guidance (look like a
  helpful villager, consistent story, calm defense, steer via trusted villagers,
  stack votes, don't defend a doomed ally, when to fake-claim seer). Sources are
  listed in the chat log for the report.
- 2026-11-29: Werewolf strategy prompt rewritten from 15 YouTube videos about the
  classic game (Werewolf/Mafia with a seer/cop/sheriff; transcripts reviewed;
  One Night Ultimate Werewolf, jester variants and unrelated "Mafia"/"SCUM" video
  games excluded). Key additions: vote together (simulation: scattered votes are
  the biggest loss), check claims against revealed roles, read the vote record
  backwards after a wolf is revealed, vote out proven liars, night kills as clues,
  fake-vs-real seer tells, seer counter-claims immediately when a fake seer
  appears, wolves counter-claim when named, consistent speaking style across
  roles, LLM-specific cautions (no misquotes, no "yesterday" on Day 1, beware Day 1
  pile-ons on one slip). Code: the Day-1 seer-reveal block now lifts when another
  player claims seer or the seer is under pressure (`SEER_ALERT` in the briefing).
- 2026-11-29: Practice vs Reference Strong (7 players), our villager lost. The
  "silence" rule fired correctly, but the model then invented Day-1 "voting
  patterns" when no vote had happened. Fix: reject past-vote evidence before the
  first vote. Logging: the agent now prints every death (with role) and each
  day's full vote result as `[record]` lines, so games can be reviewed.
- 2026-11-29: Research-driven upgrade after 4 more losses (Practice: 3x Strong,
  1x Medium/Easy). Diagnosis from [record] lines: seers twice let a player they
  had cleared get voted out on Day 1; a fake seer went unanswered because our Day-1
  rule blocked the real seer from speaking; the wolf missed the claimed seer at
  night because the reference agent's claim wording wasn't parsed, and
  counter-claimed a day late; villagers' no-information Day-1 votes landed on the
  real seer.
  Sources: mafiascum.net (Beginner's Guide; D1 lynch vs no-lynch math; cop-claim
  EV analysis: a cop should stay hidden unless he or his cleared player is the
  lynch target, EV 7/9 vs 2/3), werewolv.es strategy and seer guides, Braverman,
  Etesami & Mossel (2008, Annals of Applied Probability), Werewolf Arena (Google,
  2024), Xu et al. (2023, LLM agents + RL for Werewolf), Wu et al. (2024, Thinker),
  "Strategy Adaptation in LLM Werewolf Agents" (2025).
  Changes: robust seer-claim parsing; `KEY_ALERTS` at the top of every prompt
  (counter-claim now / defend a cleared player / reveal a found wolf / wolf named
  by a seer); heuristic suspicion scores from the record; seer reveal policy
  (found wolf, fake seer, cleared player or self under pressure, endgame);
  narrower invented-vote check; 3 attempts for Werewolf answers; self-consistency
  (3 samples, majority) for day votes; optional WEREWOLF_MODEL for a stronger
  Werewolf-only model; strategy prompt rewritten (always eliminate, count to
  parity, wolf tells, concise wolf play, lie by omission, join existing wagons).
- 2026-12-01: Results after the research upgrade: 5 wins in 5 Practice games vs
  Reference Strong (3 as wolf, 2 as villager), compared with 0 wins in 6 Practice
  games (Easy/Medium/Strong) before it. Wolf play worked as designed (killed the
  claimed seer, counter-claimed seer with fake results on living players); villagers
  reasoned from revealed roles and coordinated votes. Fix: the Day-1 "invented
  votes" check now only rejects voting patterns/records/"yesterday", since reference
  agents announce their votes in chat and citing those is legitimate.
