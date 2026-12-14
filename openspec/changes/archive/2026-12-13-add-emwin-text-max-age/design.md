# Design

## Context

See `proposal.md` for the motivation. What the previous change (`add-emwin-text-expiry`) left in place:

- **One function decides expiry.** `text_past_end(row)` in `web/app.py` compares the stored `expires_time` with the injected clock, per request. `text_entry()` puts the result on every entry as `past_end`. The catalog filter, the history label and the bulletin page all read that one value.
- **Expiry is presentation only** (an `AGENTS.md` invariant). Web decides it; ingest never changes a row's status because of it; nothing is stored.
- **`expires_time` is `NULL` for a bulletin with no usable end time**, including one whose zone-line time was rejected.
- **`issued_time` is ISO UTC** from the KWIN timestamp, on every row.
- **Both processes share one `.env`.** `SATDS_EMWIN_TEXT_LOCAL_OFFICE` set the pattern for a web-only setting: stored as text, read through a property, and checked in `validate_settings` for the web role only, so a typo can't stop ingest.
- **The README settings table is tested** against `Settings` (`tests/test_readme.py`).

## Goals / Non-Goals

**Goals:**

- The limit takes effect at web's next start, with no migration and no re-read.
- One place still decides "expired", so the catalog, history and bulletin page can't disagree.
- A bad value of the new setting never stops ingest.

**Non-Goals:**

- Storing a computed end time in the index.
- Changing what `expires_time` means in the database or the API.

## Decisions

### 1. Compute the age limit in web, from `issued_time`

`text_past_end` gains a second branch: when `expires_time` is `NULL` and a limit is configured, the bulletin is past its end once `issued_time` plus the limit is not later than the clock. The comparison stays in ISO strings, like the existing one: the clock minus the limit, formatted, compared with `issued_time`.

Alternative considered: ingest writes `issued_time` plus the limit into `expires_time` when a bulletin states none. Rejected: it needs a read-version bump and a full re-read every time the setting changes, and it loses the difference between a stated end and an assumed one, which the bulletin page and the API show.

### 2. The setting is text in `Settings`, parsed by a property, checked by web only

`Settings.emwin_text_max_age_hours: str = "36"`, with an empty-means-default validator like the one `emwin_text_national` has. A `str` field takes any text from the environment, so `36h` can't fail while `Settings` is built, in either process. Its default is the documented default, so `tests/test_readme.py` checks the README row with no change to the test.

One module-level function in `config.py` parses the text and returns the hours, or raises `ValueError` with the reason. Two callers:

- `validate_settings` calls it inside the web branch only, and turns the error into `ConfigError` starting `SATDS_EMWIN_TEXT_MAX_AGE_HOURS:`. It must not be called before the role test, as `emwin_text_local_office_code` is: that property never raises, and this function does.
- The property `emwin_text_max_age` returns a `timedelta`, or `None` for `0` (limit off). For a value the function rejects it returns the default, 36 hours, and does not raise. Production never reaches that (`cli._cmd_web` validates before the app is built), but `create_app` without validation must still work, as `test_unvalidated_local_office_marks_nothing` establishes for the local office.

`create_app` reads the property once, next to `local_office`, and `text_past_end` closes over the result.

Accepted form: a whole number in ASCII decimal digits (`^[0-9]+$` after stripping spaces), parsed as an `int`. That is stricter than Python's `int()`, which also takes `1_000`, `+5`, `-0` and digits of other scripts. A fraction (`1.5`, `36.0`) is rejected: the default was chosen in hours, and nothing measured needs a finer limit. Accepted values: `0`, or 1 to 8760 (one year). The upper bound keeps the date subtraction in range.

Tests set the field as text: `make_settings(..., emwin_text_max_age_hours="24")`. A number there is a pydantic error.

Alternatives considered:

- **An `int` field with default 36.** Rejected: pydantic rejects a non-number while building `Settings`, in both processes, so `SATDS_EMWIN_TEXT_MAX_AGE_HOURS=36h` would stop ingest for a setting it never reads.
- **A `str | None` field, unset by default, like the local office.** Rejected: the README table test formats an unset default as `unset`, so the row could not say `36` without special-casing this field in the test.
- **Unset means off, like `SATDS_RETENTION_DAYS`.** Rejected: the user asked for a 36-hour default, so off needs its own value.

### 3. The entry says why a bulletin is expired

`text_entry()` keeps `past_end` (true for either reason) and adds `aged_out`: true only when the bulletin has no end time and is past the age limit. The catalog and the history label use `past_end` alone. The bulletin page uses `aged_out` to choose the notice:

- stated end time passed: "This bulletin has expired. It is kept here as a record." (unchanged)
- age limit passed: "This bulletin states no end time and is more than 36 hours old. It is kept here as a record."

The age notice carries `data-expired`, like the other one. The number comes from the setting (`36`), and "1 hour" in the singular. The "expires … / expired …" item on the Issued line is shown only when `expires_time` is set, as now.

### 4. The API field does not change

`expires_time` stays the stated end time, `null` when there is none. The README states the rule and the setting so a client can apply it to `issued_time` itself.

Alternative considered: return the computed time in `expires_time`. Rejected: it would present an assumed time as the bulletin's own.

### 5. Catalog wording

- Introduction, limit on: "…once that bulletin has passed the end time it states, or is 36 hours old when it states none; its history is kept." With the limit off, the clause about age is left out.
- Empty message: "No bulletin is current: the newest bulletin of every product has expired."

### 6. Tests that assert the old rule

Three tests in `tests/test_web.py` from the previous change encode "no end time never expires" and change:

- `test_catalog_leaves_out_products_whose_newest_bulletin_is_expired`: `AFDMRXTN` (no end time, 74 hours old at `EXPIRY_NOW`) is expected in the list. Its seed row moves to six hours before `EXPIRY_NOW`, and a new stale no-end-time row is added that must be left out.
- `test_bulletin_with_no_end_time_is_listed_at_any_age`: becomes the test of the limit turned off, and new tests cover the limit and its boundary.
- `test_bulletin_page_shows_the_end_time`: its `afdindin` case at 2026-12-15 (85 hours after issue) now shows the age notice. The test asserts on `data-expired`, which is now present, and on the string "This bulletin has expired", which the age notice does not contain; it needs a third outcome.

`test_history_marks_only_bulletins_past_their_end_time` needs care in two places:

- It also asserts that `/emwin/text/afdmrxtn/` shows no "Expired". That holds only once the `AFDMRXTN` seed row has moved, as above.
- Its no-end-time `NPWMRXTN` row is 30 hours old at `EXPIRY_NOW`, 6 hours under the default limit by accident. Move it to a few hours old and say why in a comment, so a later change of the default doesn't break it silently.

Tests that use `clock=lambda: NOW` are unaffected: `NOW` is 2025-12-07, a year before every fixture bulletin was issued.

## Risks / Trade-offs

- **A reception gap empties the routine sections.** If nothing is received for 36 hours, forecast discussions and national products all pass the limit and leave. With default settings (national products only) that is the whole catalog. → Consistent with the rule: they are that old. The page then says no bulletin is current, or shows only products with a later end time.
- **The spacing figures come from about five days of history.** Each once-a-day product shows about four intervals, and a product issued only on weekdays or once a week would not show its longest gap at all. Such a product leaves the catalog between issues under any limit near 36 hours. → Not seen so far. The setting can be raised if one turns up.
- **Reports leave after a day and a half.** A Local Storm Report or damage survey is off the catalog 36 hours after issue. → The user's choice. The history page keeps them, and the setting can be raised or turned off.
- **A once-a-day product that skips an issue leaves the catalog** about 12 hours after the missed one was due. → Accepted; the three such products measured were 24.0 to 25.3 hours apart with no skipped day.
- **A low setting hides routine products between issues.** Below about 15 hours, products replaced twice a day start to blink off. → The README says what spacing the default was chosen for.
- **During a future re-read catch-up, a zoned bulletin not yet read again has no `expires_time`** and falls under the age limit. → It only matters for a product whose newest bulletin is over 36 hours old and still in effect, for the minutes until it is read again.
- **A wrong host clock** hides or keeps everything, as with stated end times. → No mitigation added.

## Migration Plan

1. Deploy and restart web. Ingest needs no restart for this change, but `docker compose up -d --build` restarts both. With the variable absent from `.env`, the limit is 36 hours.
2. Rollback: redeploy the previous image. Nothing was stored, and the old code ignores the variable.
