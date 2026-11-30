# Pokémon VGC doubles strategy

Format: both players snake-draft 6 Pokémon from a shared pool of 18 (Item Clause),
then each brings 4 of 6 to a doubles battle (2 active per side). Every match is
worth one win in the standings, so play solid, low-risk VGC.

## Draft (you have only seconds; decide fast)
- Build a TEAM. Aim for: a Fake Out user, an Intimidate user, a speed-control
  move (Tailwind, Trick Room, Icy Wind, Electroweb, Thunder Wave), at least two
  strong attackers, and a mix of physical and special damage.
- Cover weaknesses: avoid stacking Pokémon that share a weakness (e.g. three
  Ground-weak Pokémon). Use your general knowledge of each species' types.
- Prefer proven VGC threats and Pokémon with Protect plus spread moves.
- Deny: if a card would fit the opponent's roster perfectly or is the best
  remaining threat, taking it is also a good pick.

## Team Preview (bring 4, lead 2)
- Use `team_preview_facts`: bring Pokémon that hit the opponent's roster super
  effectively and are not threatened by many of their STAB types.
- Lead with a strong pair: Fake Out or Intimidate support plus a hard hitter,
  or a speed-control user plus an attacker. Keep a safe switch-in in the back.

## Battle turns
- Read `battle_summary` (HP, status, boosts) and each option's `analysis`
  (effectiveness against each target, STAB, ally-hit warnings).
- Prefer a KO: focus both attacks on one opponent when one attack alone will not
  KO it, especially the faster or more dangerous foe.
- Never use a move marked NO EFFECT. Prefer 2x/4x options and STAB moves; avoid
  resisted options unless nothing better exists.
- Never target your ALLY on purpose unless it is a support move meant for them.
  Spread moves marked "ALSO HITS YOUR ALLY" are bad unless your ally is immune
  (e.g. Flying type vs Earthquake) or the damage to foes clearly wins the game.
- Fake Out only works on a Pokémon's first turn on the field: use it then on the
  bigger threat, otherwise pick a real attack.
- Protect a Pokémon that is about to be KO'd or double-targeted while your
  partner attacks; do not Protect two turns in a row (it usually fails).
- Switch out a Pokémon that is threatened by a super-effective attack and cannot
  KO first, if a teammate in the back resists that attack.
- Set up speed control (Tailwind/Trick Room/Icy Wind) early when it flips the
  speed matchup.
- After a faint, bring in the Pokémon with the best matchup against the
  opponent's current actives.
