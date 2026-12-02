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
- 2026-12-01: 12-player self-play test completed (village won in 4 days; seer
  revealed with a wolf hit and the village resolved 4 competing seer claims
  correctly). Flaw found: all 3 wolves fake-claimed seer after one was named, which
  exposed the whole wolf team. Fix: only the named wolf, or the first wolf if no
  wolf has claimed yet, gets the counter-claim alert; other wolves are told not to
  claim seer. Strategy prompt: "At most one wolf should ever claim seer."
- 2026-12-01: Second 12-player self-play (village won, but a villager was
  mislynched on Day 3). Bug: the seer-claim detector counted players talking ABOUT
  the seer ("revealed as the seer", "Player11's seer claim", "I checked the vote
  record") as seer claimants, producing a false "four seer claimants" alert. Fix:
  only first-person claims count ("I'm the seer", "seer here", "my check",
  "I checked PlayerN", sentence-initial "As the seer,"); "I'm not the seer" is
  excluded. Test added with the exact phrases from this game.
- 2026-12-01: Two general fixes from the same game. (1) "Who is being pushed"
  (attention) now counts only pressure sentences (vote, suspect, wolf, eliminate,
  favor, coordinate, push, target, lying, fake) and ignores questions, so a
  neutral "Player0, who are you leaning toward?" no longer makes the seer reveal.
  (2) The rule forbidding a wolf from voting a fellow wolf now lifts when at least
  half of the other living players are pushing that wolf; wolves also get a
  KEY_ALERT to stop defending a doomed ally. In the game the hard block forced
  both remaining wolves onto a different player, and the village later found them
  through exactly that vote. This makes the code match the strategy prompt, which
  already said to vote with the majority on a doomed ally. Two tests added.
- 2026-12-01: Fourth 12-player self-play (wolves won). Earlier fixes worked: no
  false seer claims, the seer stayed quiet on Day 1, revealed a wolf hit on Day 2,
  only the named wolf counter-claimed, and the other wolves voted out their doomed
  partner. Two general weaknesses fixed: (1) the Day-1 "no vote record yet" check
  also rejected negated phrases like "there is no voting record yet" (7 rejected
  drafts, 3 players fell back to silence); negated mentions are now allowed.
  (2) Suspicion scores treated every vote alike, so wolves who joined a unanimous
  vote on their partner looked as clean as anyone, and the village read "a revealed
  wolf voted for Player5" as evidence against Player5 and voted out a villager.
  Now votes that joined the majority count 1 point instead of 2, and a revealed
  wolf's off-majority vote on a player gives that player -1 ("wolves rarely vote a
  partner"). Strategy rule 4 says the same. Two tests added.
- 2026-12-01: Two more 12-player self-plays (wolves won both). Day-1 rejections are
  gone and wolves bussed doomed partners as intended. Critical bug: once the real
  seer was dead and revealed, a wolf who had fake-claimed seer became "the only
  living seer claimant", so the briefing told villagers to trust them and the
  check_action rule BLOCKED every villager vote against them (dozens of rejected
  votes, a villager lynched instead, then all-abstain days). Fix: there is only one
  seer, so once a dead player is revealed as the seer every living claimant is a
  proven liar: no "uncontested" label, +6 suspicion, a villager KEY_ALERT, and the
  block is lifted. Strategy prompt says the same, and the "a wolf's vote on you"
  hint is now described as weak, never stronger than a proven lie. Test added.
- 2026-12-01: Final 12-player self-play (village won on Day 3). The proven-liar fix
  worked: after the real seer died, villagers voted out both fake claimants with no
  rejected votes. Last bug: when the seer named a wolf on Day 1, ALL three wolves
  counter-claimed seer at the same moment (each got the alert before seeing the
  others' claims), which exposed the whole team. Fix: only the wolf who was named
  counter-claims; its partners are told not to claim seer and to vote with the
  majority if the village is set on it. Strategy prompt updated. Test added.
- 2026-12-01: Full review of every rule for edge cases not yet seen in a game.
  Fixed: (1) a lone seer claimant whose claimed result contradicts a revealed role
  is no longer "uncontested" or vote-protected (+3 suspicion); (2) a dead wolf's old
  seer claim no longer tells living wolves not to claim, and a named wolf is never
  told not to claim; (3) only living players' pushes count toward a "doomed" ally
  (dead players and narrator lines ignored); (4) the seer is only forced to name
  found wolves that are still alive; (5) the wolf leak check no longer rejects
  "PlayerX was revealed as a wolf"; (6) "lack of information" / "hasn't shared"
  are no longer rejected as silence accusations; (7) if every vote answer is
  rejected, the fallback is now a legal non-abstain vote that passes every rule,
  ranked by suspicion score (before: the first legal action, which could be an
  ally or a cleared player). Tests added; full suite passes except the starter's
  known Red Alert placeholder test.
- 2026-12-01: Changes for the real tournament (our agent is ONE seat among other
  teams' agents) and from a second literature review:
  * Removed the hard block on villagers voting a lone seer claimant. In self-play
    the real seer (us) always counter-claims; against other agents a wolf can
    claim first and the real seer may stay silent, so the block could protect a
    wolf. The briefing still says to trust an uncontested claim unless the record
    contradicts it.
  * Wolf partners may be other teams' agents and never see our kill list: wolves
    now name the night target to partners by private message, follow a partner's
    named target at night, and the briefing keeps the private wolf chat
    (`private_chat_with_fellow_wolves`) because it can scroll out of the 30
    recent messages.
  * `wolf_mode` (Nakamori et al. 2025, strategy adaptation raised wolf win rates):
    SUPPORT (low profile) when 2+ living players push us, else ATTACK (reinforce
    existing suspicion on a non-wolf).
  * Persuasion: ask for the vote first, then the reason (AIWolf expert agents);
    keep it short (Werewolf Arena: verbose/formal messages read as suspicious);
    never repeat a point (Werewolf Arena: late-game repetition).
  * Kept, and now backed by sources: no abstaining (Xu et al.: pure LLM agents
    abstained 69% of the time facing two seer claims); seer reveals on a wolf hit
    or pressure rather than immediately (Werewolf Arena: GPT-4's delayed reveals
    had the highest unmask and belief rates); computed facts instead of LLM role
    guesses (Nakamori et al.: LLM role estimation ~0.30 accuracy hurt villagers).
- 2026-12-01: Results after the tournament changes, 8 test matches
  (vs Reference Strong 2 of 4, all but one as wolf; 9-of-10 seats vs another team's
  agent: village won by Day 2; 7-player self-play: village won; two 12-player
  self-plays split 1-1). No bugs, no rejection loops; wolves now coordinate the night
  kill by private message. Two general Day 1 weaknesses fixed: (1) every player asked
  "who is your suspect?" and nobody named one, so the Day 1 vote split into a tie
  (no elimination); the strategy now says to name a provisional target and, when
  voting, join the candidate with the most support. (2) A random Day 1 vote for the
  player later revealed as seer got a villager voted out; Day 1 votes now count 1
  point instead of 2, and the prompt says to weigh them lightly. Test added.
