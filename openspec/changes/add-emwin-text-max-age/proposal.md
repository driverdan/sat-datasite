# Proposal

## Why

The text catalog now leaves out a product whose newest bulletin has passed the end time it states (change `add-emwin-text-expiry`). A bulletin that states no end time is still listed whatever its age. At 2026-12-14 02:00 UTC the catalog showed five such rows that were two or three days old: two Local Storm Reports, a Tsunami Information Statement and two Space Weather Alerts, all from 11 or 12 December.

About 46% of products have no end time. Most are routine and replaced within hours, so they never look stale. The ones issued only when something happens stay at the top of their row until the next event.

## What Changes

- A new setting, `SATDS_EMWIN_TEXT_MAX_AGE_HOURS`, default 36: the maximum age of a bulletin that states no end time. It is a whole number of hours: `0` turns the limit off; otherwise it is from 1 to 8760.
- A bulletin with no end time is expired once it is that old, counted from its own time (the KWIN timestamp). Everything the site already does for an expired bulletin then applies to it.
- **The text catalog and `/api/emwin/text/products` no longer list a product whose newest bulletin has no end time and has reached the maximum age.** **BREAKING** for a client that expects those products in the list.
- The product history page marks such bulletins "Expired", as it does the others. The bulletin page says that the bulletin states no end time and is older than the limit.
- `expires_time` in the JSON API stays the end time the bulletin states. It is still `null` for these bulletins.
- A bulletin whose stated end time is unusable (not a real day and time, or more than 10 days from its own time) already counts as having none, so it gets the limit too.
- Only web reads the setting. A bad value stops web at startup with a message and never stops ingest.

Why 36 hours and not 24, measured on the live history at 2026-12-14 02:00 UTC (32 listed products with no end time; the folder held about five days of bulletins, so each once-a-day product shows about four intervals):

- The five stale rows are 45 to 74 hours old. Either limit removes them.
- 24 products are replaced at most every 15 hours. Neither limit affects them.
- Three products come once a day, 24.0 to 25.3 hours apart: the Preliminary Extended Forecast Discussion, the Day 3-8 Fire Weather Outlook and the Daily Space Weather Summary. At 24 hours each would leave the catalog every day until its next bulletin arrived. At 36 hours they stay listed, with about 10 hours to spare for a late or missed issue.

Out of scope:

- A different limit per type.
- Reading the validity window that some bulletins state in their own words (Space Weather Alerts have "Valid From" and "Valid To" lines).
- Any change to ingest, the index or retention.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `emwin-text`: a bulletin with no end time expires at the configured maximum age instead of never; the catalog, product list, history page and bulletin page treat it as expired from then on.
- `app-configuration`: the new maximum age setting and its validation at web startup.

## Impact

- `src/sat_datasite/config.py`: the setting, its parsed value and the web-only check.
- `src/sat_datasite/web/app.py`: the one function that decides whether a bulletin is expired, and the entry it builds for the templates.
- `src/sat_datasite/web/templates/emwin_text_catalog.html` and `emwin_text_bulletin.html`: wording, with the configured limit.
- `tests/test_config.py`, `tests/test_web.py`: three web tests added by `add-emwin-text-expiry` assert the old rule and change.
- `README.md` (settings table, "Expired bulletins" paragraph, route table), `.env.example` and `AGENTS.md` (the expiry invariant).
- No migration, no new route or dependency. Nothing is read again. Takes effect when web restarts.
