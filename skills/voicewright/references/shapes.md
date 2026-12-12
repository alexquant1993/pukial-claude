# Machine-writing shapes to keep out

These are the shapes a model reaches for by default. In English some of them are fine craft used
sparingly; carried into another language they are the main reason lines sound translated. In the
first run every one of the 28 Spanish lines the owner rejected carried at least one of S1-S10, and
none of his approved lines did. A native writer may still use one when it is how people really
talk: the point is that **none of them is a default**.

Codes are shared by `taste.md` files, the gates' flags and the judge's prompts.

| # | Shape | What it looks like | Why it fails |
|---|---|---|---|
| S1 | **Setup and twist** in two dry sentences | A statement, a full stop, a short punch that turns it ("Almost bought it. Almost.") | The signature machine joke; in Spanish it reads as a translated deadpan beat |
| S2 | **The aphorism** | A general truth with a generic subject ("Starting is easy. Continuing is what you did.") | Sounds like a poster, not a friend |
| S3 | **"Not X. Y." contrast** | "It wasn't luck. Luck doesn't come back that often." | A rhetorical device, rarely how people text |
| S4 | **Repetition and triples** | "Again. And again. And again." / "You came back, and came back, and came back." | An English rhythm device |
| S5 | **The object as a character** | The purchase "hoped", "got dumped", "didn't know who it was dealing with" | Constructed; works only when it rides on a real idiom |
| S6 | **Literary or written phrasing** | Correct words nobody says in a message ("duly noted", "time did its thing", "end of story") | Formal or bookish register at a casual moment |
| S7 | **Narrator mini-story** | The speaker recounts what it thought or planned, then reverses ("I had a joke saved for when you quit. Threw it away.") | Narrates instead of talking to the person |
| S8 | **Formula opener** | The same subject phrase starting every line of a group ("You two ..." on every couple line) | Reads as a template; also a sign the group was written from one idea |
| S9 | **English emphasis carried over** | A stressed pronoun at the end ("like YOU did" → "como hiciste tú"), "that thing" as subject ("Eso sigue ahí") | Natural in English, stiff in Spanish and most Romance languages |
| S10 | **Calque of an English line** | The English line's idea **and** its order and rhythm, in the target language's words | The meaning may travel; the shape may not |
| S11 | **Status report instead of a feeling** | "Your streak is still standing." | The approved version gives a feeling ("I like how your streak is going") |
| S12 | **Hedged waiting servant** | "I'm here, in case you want to ..." | Passive, says nothing about the person; nudges fail when they hedge |
| S13 | **A vague "it" (double meaning)** | A verb with "lo", "la", "it" or "a thing with me" and nothing it refers to ("¿Lo hacemos ahora?", "want to do one tiny thing with me?") | On a lock screen, with no context, it reads as innuendo or as something creepy; the owner read three such lines as sexual |
| S14 | **A coinage repeated across the group** | The writer's own phrase on half the lines ("today's small step" in 12 of 24) | A phrase nobody says, made to look like a convention by repetition |
| NS | **Nobody says this** | A combination of correct words that no native uses ("propósito de lunes") | Translationese; the attestation note often (not always) catches it |
| OFF | **Off the moment's purpose** | A greeting at a celebration; a reminder of the item still for sale on a "you resisted" screen | Fails the brief, however natural the words |

## What transfers between languages and what does not

**Transfers:** the moment, the feeling, the personality's attitude (where it stands, what it cares
about, how far it teases, what it teases), and the hard rules.

**Does not transfer:** sentence shapes, rhythm, punctuation habits, loudness. Each language says
it the way its people talk, and the market card records how. "Calm by default, no exclamations" is
an English-born style choice, not a hard rule: Spanish casual text uses `¡…!` as a normal
intensity marker, while German and Dutch readers may find enthusiasm insincere. Measure it from
native examples of the same genre; do not assume.

## Per-language traps seen so far

- **Spanish:** stressed `tú` at the end of a sentence; `Eso` as subject; `ustedes dos` as a couple
  formula (use the plural verb instead); calques like `le sumamos` (people say `¿hacemos…?`);
  gendered words about the reader (`orgulloso`, `seguro`, `bienvenido`: rephrase with `te` plus a
  verb, epicene nouns, or describe the action); Spain-only words in Latin American copy (`vale`,
  `vosotros`, `guay`) and country-only slang in pan-regional copy (`chido`, `bacán`, `posta`).
- **English:** reward framing (`earned`, `deserve`, `treat yourself`) reads preachy in money and
  health products; therapist voice ("it's okay to feel..."); hype words (`amazing`, `incredible`)
  on small moments; "Not today, Satan"-style meme quotes that date quickly.
- **Any language:** the same opener in a group; emoji used as metaphors (a rocket for growth) where
  only reaction emoji (😊 🙌 👏) read as a friend's message.

## How to use the codes

- In `taste.md`, tag every rejected line with its codes and the owner's reason.
- `scripts/gates.py` flags S1, S3, S4, S8, S13, S14 and (for Spanish) S9 automatically; the rest
  are for the judge and for you when you read the drafts. S1 skips a closing question: "¿Vamos?"
  after a sentence is an invitation, not a punchline.
- When a whole group fails, count the codes: if one dominates, change the writers' brief, not the
  ban list.
