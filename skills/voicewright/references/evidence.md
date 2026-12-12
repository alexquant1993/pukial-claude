# Why it works: the evidence behind each step

Read this once, so you can explain a step when the owner asks "why are we doing this?" and so you
do not drop a step that looks optional.

## The failure this skill fixes (first real run, 2026-12)

An expense-tracking app needed short personality lines (milestone cards, a "decided not to buy"
screen, a reminder push) in English and Spanish. The owner is a native Spanish speaker.

- **Before:** AI writers produced about 50 Spanish lines; two AI reviewers passed them. The owner
  rejected about 26. His reasons, line by line, fell into a few patterns: the lines copied the
  English shape (a setup and a twist in two dry sentences, deep-sounding sayings, "No X. Y."
  contrasts, triples, the purchase as a character), used written or literary words nobody texts,
  and invented combinations of correct words that no one says ("propósito de lunes" when the real
  joke is "el lunes empiezo"). The reviewers, from the same model family as the writers, shared
  those blind spots. His summary: "use phrases that people actually use and would say naturally
  ... not straight translations."
- **After, with this pipeline:** 931 candidates were written and gated, 192 shown, and the owner
  approved 188 (Spanish 96: 92 ✓, 3 ✗ with reasons, 1 edited; English 96: 95 ✓, 1 ✗). The judge
  (Codex, another model family), calibrated on his earlier verdicts, agreed with him on 98% of
  held-out pairs and 92.9% balanced keep/cut accuracy on the first round, with no tuning.

## What the research says, step by step

Sources were read in December 2026; the full write-up lived with the first product. Strength is
noted for each.

| Step | Evidence | Strength |
|---|---|---|
| **Brief in the target language, no English line** | English-language prompts lowered the naturalness of non-English output; LLM text generated directly in Spanish and German still carried translationese (a classifier flagged 35-57% of direct generations as "translated"; annotators cited unusual word combinations). | Moderate, peer-reviewed |
| **Harvest real phrases, give retrieved native exemplars** | RASTA (ACL 2025): five retrieved native examples raised style alignment (formality +56%, politeness +32%) at almost no cost; annotators preferred it about 60% of the time. Rules alone ("be natural") do little. | Good for the mechanism |
| **Gate machine-writing tells** | The most-used "humanizer" tell lists start with dramatic contrasts, one-line closers and deep-sounding sayings. In the Spanish humour task HAHA 2026, machine jokes were about twice as long and followed a tidy setup, transition, punchline pattern. | Practice plus participant analysis |
| **Attestation (do these word pairs occur in real speech?)** | The pieces are proven (subtitle frequencies predict human word processing), but no study validates it for creative lines. **In the first run it did not separate approved from rejected lines** (5 of 7 approved lines had a word combination absent from both corpora, as did 23 of 28 rejected ones). So it is a note shown to the judge and the owner, never a cut. | Unproven; measured weak |
| **Judge from another model family** | LLM judges recognise and favour their own generations (NeurIPS 2024). Different families also converge on similar ideas, so "more agents" does not buy nativeness. | Well supported |
| **Pairwise, calibrated to the human** | Pairwise judging aligns with humans better than scores; judges must be validated against human grades, and criteria drift once people see real outputs. The humour tasks HAHA 2026 and CLEF JOKER rank by pairwise battles with Bradley-Terry or Elo. | Well supported |
| **Persona panels only for reach** | Persona prompting often fails to match real respondents and flattens cultural variance; LLMs know Spain's vocabulary best and Chile's worst. Useful as a coverage check ("would this confuse someone in Bogotá?"), not as a native's verdict. | Weak as a judge, fine for reach |
| **Rotation after launch** | Duolingo picks reminder templates per learner with a recovering bandit, and template effectiveness differs by language. The only proven way to know what lands in a market is to measure it there. | Production evidence |

## Lessons from the first run that shaped the scripts

- Reddit and most social sites blocked automated reading; the Corpus del Español needs a login;
  web search returns titles, not quotes. What worked: OpenSubtitles (a sample and the top
  sentences list), TUBELEX (YouTube) word lists and its KenLM model, a public tweet dataset
  searched through the Hugging Face datasets server, Tatoeba (weak, idioms only), Hacker News
  comments through the Algolia API for English. `references/harvest.md` has the how.
- A plain `curl | gunzip` of the OpenSubtitles dump silently stopped at 30-55%; streams now resume
  with HTTP Range.
- Writers cannot be set to a high temperature, so the instruction carries the range: write wide,
  take risks, one bank phrase per line, no two lines in a group on the same phrase or opener.
- "Reward" words (earned, deserve, a prize) read as preachy for a money app and were cut: each
  product finds its own such words, which is what the ban list is for.
- A reach "miss" in a big market moves a line below the shown set rather than cutting it.
- The owner's ticks were fast because the page grouped lines by moment and personality, showed
  the bank phrase each line used, and remembered his marks.

## Lessons from testing the skill (2026-12, three jobs, with and without the skill)

- **Quick depth failed on new personality lines.** 12 evening nudges for a made-up habit app, at
  quick depth with an untuned Claude judge: the owner approved 1 of 12 (the run without the skill
  got 4 of 12). His words: "one part sounds good, but then the other doesn't." Every line was built
  on a real phrase, and the real phrase was fine; the words glued around it were not. The judge
  ranked the worst line first. Hence: personality lines for an unjudged product are always deep,
  the judge names each line's weakest part, and the owner approves the bank first.
- **A vague "it" reads as innuendo.** A setup rule ("never name the habit") left writers with
  "¿Lo hacemos ahora?" and "want to do one tiny thing with me?", which he read as sexual. Hence the
  S13 flag and the rule that a rule taking the subject away must give a stand-in.
- **Concrete copy did well at quick depth.** A bakery homepage (hero, about, hours, a cake order
  button) in both languages: most skill lines approved, and he preferred them to the baseline's
  slogan-like lines ("Pan de verdad, a la vuelta de la esquina."). Inspecting 20 interface texts:
  the skill did better, though the baseline was "not really off either".
- **His ticks overruled two of the gates' ideas.** He approved "desde 1998" (the digit ban was a
  money-app rule, now a setting) and "Order your cake for pickup" (a phrase the harvest found no
  source for): a missing source is flagged for him, not cut.
- **The judge must fail loudly.** Codex ran out of quota mid-test and the error was hidden behind
  a `| tail`; the runners hid Codex from PATH to force a fallback. Now the judge switches by itself,
  says so, and exits non-zero when nothing was judged.
- **Round 2, after the fixes:** the same 12 nudges, deep, on a bank the owner approved, judged by
  Codex: he approved all 24 lines shown (round 1: 1 of 12). The bakery copy, quick: every line he
  marked was approved. The inspect job found all 10 planted mistakes, as the run without the skill
  did; he called it about the same. The cost is time: 73 minutes for the deep job, about 30 for
  the quick ones, against 1 to 2 minutes without the skill.
- **The keep-or-cut pass was stricter than him.** He approved every line it wanted to cut (17 of
  32 in the deep job, and every bakery line it cut). So its cuts became notes, the tournament sets
  the order, and the pass now sees his past verdicts and cuts only for a clear failure.
