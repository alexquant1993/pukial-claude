# App profile — <App name>

The relevance yardstick for every keyword decision. Each relevance tag (H/M/L/X) is a judgement
against this page, so keep it short, concrete and true. Visible fields (title, subtitle) may only
promise what is under "What it does".

## Basics

| | |
|---|---|
| Brand (as in the title) | <Brand> |
| Platform | iPhone / iPad / Mac |
| Price model | <free / freemium / paid with hard paywall / paid upfront> (paid or hard paywall: never use "free" anywhere) |
| App Store category | <primary category> (local names go in each market file's `category_words`) |
| Launched | <no / yyyy-mm-dd> · App Store ID <id after launch> |
| Astro app id | <placeholder "temporary app" id before launch; the real App Store ID after> |

## What it does (shipped features only)

One line per feature, in the words a user would use. These are the only things the title and
subtitle may promise.

- <Feature: what the user does and gets>
- <...>

## What it does NOT do

The searches it must not chase. Phrases about these are tagged X (wrong intent) or L at best.

- <Non-feature, e.g. "no bank connection", "no social feed", "no coaching by real trainers">
- <...>

## Planned, not shipped

Features that would turn a partial fit into an exact fit once they ship. Not promised in visible
fields until then; the recheck after they ship should retag the phrases they unlock.

- <Planned feature → phrases it would unlock>

## Audience and positioning

- Who it is for: <...>
- Niche angle (e.g. couples, students, families): <...>. Use the niche words in metadata only if
  their phrases measure above the popularity floor; otherwise the angle lives in screenshots.

## Competitors (brands never to use in metadata)

<Brand names seen in the top 10s; they go into every market file's `banned` list.>

## Markets

| Listing (locale) | Storefronts it serves | Priority | Why |
|---|---|---|---|
| <en-US> | <us> | <1> | <revenue share / audience evidence> |

## Title rule

Keywords first, brand last (`Plant Care App - Brand`), brand visible in the first ~26
characters. This is the owner's default; change it here if this app needs brand-first.
