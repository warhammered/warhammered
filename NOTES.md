# Profile cards — how they are built and refreshed

Three SVGs drawn from live GitHub data by `cards/cards.py`. Text is set as outlines, so they render identically on every machine and depend on no font CDN.

| Card | Content |
| :--- | :--- |
| `stats.svg` | Commits and pull requests |
| `projects.svg` | BhaiCode, Admium, Tunely, Regravity — mark, one line, domain, stars |
| `bento.svg` | 2026 in review: commits, best streak, busiest month, busiest day, stars, top languages by bytes, a week-per-cell strip |
| `activity.svg` | Heatmap of the year, current streak, year total |

No figure appears twice: the stats row keeps commits and pull requests, the bento owns stars, streaks and the busiest month and day. Every card prints the window it covers — `1 Jan – 14 Dec 2026` — so the two contribution figures reconcile: 6,890 commits, 7,248 contributions of all kinds including pull requests and issues.

## Refresh

```bash
cd cards && python cards.py
```

That is the whole maintenance story. It queries GraphQL **through the `gh` CLI**, which is authenticated as the account owner, so the numbers include private-repo activity: gh sees about 7,244 contributions for 2026 where the public API sees 7,236. A token in CI would report public-only figures, which is why there is no scheduled Action — the numbers would quietly drop.

Then commit `cards/` and push. `data.json` records what the cards were drawn from; `python cards.py --offline` redraws from it without touching the network.

Dependencies: `gh` (authenticated), `fonttools`, `brotli`, `pillow`.

## What is committed and what is fetched

The avatar is fetched once into `cards/assets/` and cached. The four product marks are committed files, because the marketing sites are not reliable sources:

| Card | Mark | Source |
| :--- | :--- | :--- |
| BhaiCode | robot | `bhaico.de/brand/favicon.svg` |
| Admium | `a` + emerald dot | rebuilt from `admium-landing`'s `WordmarkLogo.tsx`: lowercase, extra-bold, `emerald-500` dot. The `#863bff` favicon and `public/logo.png` are both stale or placeholder |
| Tunely | orange bars | drawn from the site's own mark. `tunely.wyvemedia.com` links `<link rel="icon" href="/logo.svg">` at a file that returns an empty 0-byte body, so the site's own tab is blank too — worth fixing there |
| Regravity | gradient `R` | `regravity/assets/logo.png` in the public repo |

Fonts, both OFL and committed: DM Sans (400/500/700) for text, JetBrains Mono (500) for labels, Instrument Sans instanced at 700 for the Admium wordmark.

## Honest notes

- **The commit figure is flattered.** `contribution_hack` in the private repos holds 52,600 commits and GitHub counts them in `totalCommitContributions`.
- **Stars earned is 1**, from `regravity`. It is real, so it is shown.
- **Every card is a fixed 860px image**, so on a phone GitHub scales it to about 45%: names land near 9px and the heatmap becomes texture. That is how fixed-width profile cards behave; a second 400px-wide set behind `<picture>` would fix it and roughly double the assets.
- **Nothing in a card is clickable** — GitHub strips links from an SVG served as an image. The profile sidebar carries the real links.
