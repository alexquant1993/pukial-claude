# Apple's metadata rules (App Store)

What Apple indexes, what it forbids, and the conventions the engine's `lint` enforces. Sources:
developer.apple.com/app-store/search, App Review Guideline 2.3.7, App Store Connect Help
("Localize app information"), plus the vendor experiments named below.

## What is indexed

| Field | Limit | Indexed for search |
|---|---|---|
| App name (title) | 30 characters | Yes, the strongest signal |
| Subtitle | 30 characters | Yes |
| Keyword field (hidden) | 100 characters | Yes |
| Primary category name | — | Yes (so never spend keyword characters on it) |
| Promotional text | 170 | No |
| Description | 4,000 | No (it converts, it doesn't rank) |

Screenshots, in-app events and custom product pages are out of scope for this skill.

## Hard rules (a breach can get the build rejected or the keywords rewritten)

- **No competitor brands or other apps' names** in any field (Guideline 2.3.7: no trademarked
  terms, popular app names or "irrelevant phrases just to game the system"). Every brand seen in a
  top 10 goes into the market file's `banned` list.
- **No pricing words** in name or subtitle (2.3.7). In practice: never "free" (in any language) for
  a paid or hard-paywall app; for a free app it is still a pricing claim, so leave it out of visible
  fields.
- **No unverifiable claims** in the subtitle ("#1", "best").
- **The title and subtitle promise only real, shipped features.** Not an Apple rule, a conversion
  one: a searcher who taps for a feature the app lacks bounces, and a high-intent phrase you can't
  serve is worth less than the model says. Partial fits are allowed only as a known, written-down
  exception (e.g. a common phrase the market leader uses for the same partial feature).

## Keyword field conventions (lint checks these)

- Comma-separated, **no spaces** after commas (spaces inside a multi-word term are fine but cost
  characters; single words assemble into phrases anyway).
- **No word already in the title or subtitle** (Apple: "Don't repeat any words"; lint error). A
  word from the category name is wasted too; that is a scorecard note.
- **No stop words** (articles, prepositions, pronouns, the local word for "app"): Apple drops them.
- **English: no singular/plural twins** (bill/bills): Apple matches English plurals, so the second
  form indexes nothing (lint error). **Other languages:** Apple documents no plural matching, and
  the engine scores each form separately, so a pair (diario/diarios) is fine when each form earns
  measured value; the scorecard adds a note naming any form that earns nothing (advice, never a
  disqualifier).
- **No exact repeats** inside the field.
- **No competitor brands, no "free".**
- Prefer singular forms where the language allows.

## Title conventions (the owner's defaults)

- **Keywords first, brand last**: `Plant Care App - Brand`. For an unknown brand the keyword
  phrase earns the search; the brand is there to be recognised later. Configurable per app in the
  app profile.
- **Brand visible within the first ~26 characters.** iPhone search rows truncate somewhere around
  23–26 characters (vendor consensus; Apple publishes no number). `title_visible` in the market file
  sets the check; raise it to 30 only when a strong local phrase can't fit (long German or Dutch
  compounds) and say so in the report.
- Separators (`-`, `:`, `&`, `,`) count as one character and index as spaces (RadASO experiment);
  they don't count double. `&` saves characters over "and" but doesn't index as "and".
- Don't split one exact phrase across title and subtitle when it fits whole in one: exact matches in
  one field rank better than assembled ones (Incipia, small study).

## Localisation

- Each App Store Connect locale is a separate 30 + 30 + 100 character set.
- A localisation is shown to, and searchable by, users whose language is set to it, in every
  storefront that supports it (Apple, documented).
- Which extra locales each storefront indexes for everyone (cross-localisation) is **vendor-reported,
  not Apple-documented**: Canada en-CA + fr-CA is the best supported; US + es-MX and most stores +
  en-GB are reported. Score pairs with `crosslisting.py` and label the pairing as vendor-reported.

## Not covered: Google Play

Google Play has no hidden keyword field and indexes the long description (4,000 characters), so
keyword density and description copy matter there and this engine's field model does not apply.
This skill decides App Store metadata only.
