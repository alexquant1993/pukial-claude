# pukial-claude

A **Claude Code marketplace and plugin** carrying the skills the Pukial team uses,
so every project gets them with one install and one-command updates instead of
copy-paste drift. The skills span more than one domain: a slide-deck pipeline,
a Flutter toolkit, and whatever comes next.

This repo is **both a marketplace** (`pukial`) **and a single plugin**
(`pukial`), carrying every skill. Each skill lives in its own directory under
`skills/` with a `SKILL.md` that says when it triggers and what it needs.

## Skills

| Skill | Domain | What it does | Needs |
|---|---|---|---|
| `deckwright` | Slides | Turns an idea into a slide deck: a binding spec, HTML drafts drawn on a design system (the bundled `relay` brand or your own), then a native editable PowerPoint file or a printable HTML deck, with a QA loop that proves the file opens and says what the spec said. Its intake asks about the design system, the HTML draft, speaker notes and the output before anything is built. | Python with `python-pptx` and `Pillow`; a browser the capture script can drive; Windows with PowerPoint only for the PPTX integrity and export steps. `skills/deckwright/README.md` has the map and the gate. |
| `ship-check` | Flutter | Post-development architecture gate for Pukial Flutter apps: deterministic verification and a TIER-1 grep sweep, parallel fresh-eyes review (architecture and bugs), author triage, an opt-in fix loop, and a recommend-only simplifier pass. | A repo started from `flutter-pukial-starter`: its `Makefile` targets, `.env` and FVM pin. A copy of the architecture standard ships with the skill. |
| `new-app` | Flutter | Scaffolds a new `com.pukial` Flutter app from `flutter-pukial-starter` (rename, ids, keys). | A checkout of the starter. |
| `aso-appstore-screenshots` | ASO / Marketing | Produces App Store and Google Play screenshot decks through a gated nine-phase pipeline, deterministic Pillow scaffolds, optional AI hero cards, and multi-platform or locale replication. | Python with `Pillow`; `openai` and `OPENAI_API_KEY` only for AI hero cards. |
| `aso-listing` | ASO / Marketing | Decides and rechecks an app's App Store title, subtitle and keyword field across storefronts and languages with one data-backed engine: estimated search taps a day from Astro popularity and live top 10s on a fixed 0-100 score, native-speaker and parallel review passes, cross-listing scoring for stores that search two listings, and a recheck at every data snapshot that judges each listing on that date's data alone (comparison with earlier data on request), suggests a change only for 10% more taps a day, and builds one report page: per market, the title, subtitle and keywords to use, each keyword's popularity, difficulty and score, and the best combinations. Deterministic steps are scripts (workspace setup, listings.json, market scale, reports). App Store only (Google Play has no keyword field). | The Astro Mac app with its MCP server on and a placeholder app created in it (only to fetch data; scoring and rechecks of fetched data run offline); Python 3, stdlib only. |
| `app-pilot` | Mobile QA | Drives a real iOS or Android app to run QA flows and capture store-quality screenshots: recorded paths replay with no model, TypeSafe's Jev picks steps from the accessibility tree (~0.3s, ~$0.0001), and Claude handles handoffs, onboarding and screenshot review. | Node ≥ 22.12 (`npm ci` in `runner/`), a booted simulator/emulator with the app, `TYPESAFE_API_KEY` in `~/.config/app-pilot/.env`; macOS for the OCR helper. |
| `ci-github-actions` | CI / DevOps | Keeps GitHub Actions from burning the account's minutes and stalling other repos: a read-only diagnosis script (runs per event/branch, commits tested twice, slowest steps), ten rules (push only to main + PR, concurrency, fast/full tiers, docs path filter guarded by a test, timeouts, cron cadence), an emergency playbook for exhausted minutes, and a hardened self-hosted runner recipe (dedicated VM, network isolation enforced outside it, cleanup hooks, fallback variable). | `gh` authenticated with read access; Python 3. Registering a runner needs repo admin. |
| `store-release` | Flutter / Release | Installs a fastlane store-release setup into a new or existing Flutter app: one generic Fastfile plus a commented `fastlane/release.yml`, `make release-android` / `release-rollout` / `release-ios`, Sentry debug-symbol and obfuscation-map upload under the release name the app reports, and a read-only `make release-check` that proves the Play, App Store Connect and Sentry credentials work. Walks through the one-time console setup and encodes the hard lessons (promote the internal build, bundle and signature check, release-notes limit, clean-main preconditions). | `fastlane` (Homebrew), a JDK (`keytool`), `curl`; a Play service account, an App Store Connect API key and optionally a Sentry token kept in `~/.secure_credentials/`. Store uploads are run by you, never by the skill. |
| `voicewright` | Copy / Localization | Writes, inspects and sets up the user-facing words of any product (app strings, notifications, mascot lines, website copy) so they sound native in each language: it harvests real phrases with sources, writes from them (Fable writers), gates out machine-writing shapes, ranks with a judge from another model family (Codex `sol`, calibrated on the owner's past verdicts; a warned Claude fallback), and gives the owner a review page whose ✓/✗ feed two taste layers (`~/.config/voicewright/` for every product, `voice/` in each repo). Quick and deep depths. | Python 3 (stdlib). Codex CLI for the cross-family judge (optional, with a warning without it). The shared corpora cache is fetched once by `scripts/corpus_fetch.py` (light set in minutes; deep set about an hour, 1-2 GB per language). |

Invoke a skill by asking for what it does ("build me a deck", "run ship-check",
"scaffold a new app") or by its slash name. Each `SKILL.md` lists its trigger
phrases.

## Install

```text
/plugin marketplace add alexquant1993/pukial-claude     # or your fork/org path
/plugin install pukial@pukial
```

> Installing from a local clone instead of GitHub:
> `/plugin marketplace add /path/to/pukial-claude`

### Migrating from `pukial-flutter` (before v0.3.0)

The plugin was published as `pukial-flutter` through v0.2.0, back when the only
skills were the Flutter ones. As of **v0.3.0 it is `pukial`**, because the
plugin now spans domains.

The plugin id is the identity key, so this rename does **not** carry over on
`/plugin update` — the old id simply stops existing in the marketplace. Migrate
once, by hand:

```text
/plugin uninstall pukial-flutter@pukial
/plugin marketplace update pukial
/plugin install pukial@pukial
```

Then check `enabledPlugins` in `~/.claude/settings.json`: drop any leftover
`"pukial-flutter@pukial"` entry, and make sure `"pukial@pukial": true` is there.
If you installed the plugin at **project** scope anywhere, repeat the uninstall
and install in each of those projects.

Skill invocation names change with the id: `pukial-flutter:ship-check` becomes
`pukial:ship-check`, and likewise for `new-app` and `deckwright`. Fix any saved
prompts, aliases or scripts that spell the old form.

### Keeping up to date

Updates are **not** automatic by default. A marketplace only refreshes on demand,
so an install can sit months behind without any signal:

```text
/plugin marketplace update pukial     # refresh the catalog
/plugin update                        # then pull new plugin versions
```

To have it refresh on its own, set `autoUpdate` on the marketplace entry in your
own `~/.claude/settings.json` — this is a per-machine setting, so it cannot be
turned on for you from this repo and each teammate has to do it once:

```json
{
  "extraKnownMarketplaces": {
    "pukial": {
      "source": { "source": "github", "repo": "alexquant1993/pukial-claude" },
      "autoUpdate": true
    }
  }
}
```

## What the plugin does and does not carry

The plugin distributes **skill logic**: instructions, references, scripts and
the fixtures a skill needs to prove itself. It does not carry per-repo
infrastructure. The Flutter skills expect a repo started from
`flutter-pukial-starter` (Makefile, env, FVM pin, the `dart-format` hook, which
is deliberately not bundled here so it does not double-fire). `deckwright` is
self-contained: it brings its own default design system, fonts under the SIL
Open Font License, and a gate you can run on the skill directory itself.

## Adding a skill

1. Create `skills/<name>/SKILL.md` with front matter (`name`, `description` that
   says when to trigger and when not to) and keep the router short; put the
   know-how in files next to it.
2. Bundle only what the skill needs to run: scripts with a `Run:` line, templates
   that are filled in enough to copy, no client or employer material, no
   proprietary fonts or marks.
3. Add a row to the table above and, if the skill has requirements, say them in
   the Needs column.
4. Bump the version (below).

## Versioning

Bump `version` in `.claude-plugin/plugin.json` **and** the matching entry in
`.claude-plugin/marketplace.json` together, then tag the commit. Teammates pick
it up with `/plugin update` — see [Keeping up to date](#keeping-up-to-date),
since that step is manual unless they have opted into `autoUpdate`.

Never change the plugin `name` in a routine bump. It is the identity key behind
every teammate's install record and enabled-plugin entry, so renaming it forces
the manual migration documented above.

## License

MIT - see [LICENSE](LICENSE). Bundled third-party assets carry their own
licences next to them (the fonts under `skills/deckwright/brands/relay/fonts/`
are SIL OFL 1.1).
