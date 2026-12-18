# Changelog

## 0.2.1 (2026-12-19)

- **Fix:** "Book Pronto for Monday" (an app named, no time) no longer books whatever that app has
  open. The default pick sticks to the app you name (`hermes house-help slots <date> --app pronto`)
  and to your preferred slots; if nothing in the window is open, the agent asks instead of booking.
- With `confirm_before_paying` off, the agent now books on its own only a slot that is exactly what
  you asked for (your named time, or your preferred-slot pick) and within the price cap. A nearby
  time, another app, or a time outside your preferred slots always gets a confirmation line.
- README: "No booking far ahead" now covers keeping track in your head (one bullet instead of two).
- **Fix:** a watch for one app you named ("Pronto 4pm only, watch for it") could also cover the
  other app and book it. The agent now limits the watch to the app you name (`--apps pronto`); with
  no app named it still covers both, first choice first.
- `watch add` now prints the watch's terms (apps, time, length, the price it books at on its own),
  and the agent repeats them to you, so a wrong watch shows up before it books anything.

## 0.2.0 (2026-12-19)

- **"Book Monday" with no time** now books your preferred slot when `preferred_slots` is set: the
  earliest open start inside that window, on your first-choice app (then the other app). It's
  booked like any time you name, so the usual confirmation and price-cap rules apply. If nothing in
  the window is open, the agent lists the day's open times and offers to watch the window. Without
  `preferred_slots`, it lists the day's open times and asks which one. `hermes house-help slots
  <date>` shows the pick as a `default pick` line.
- **Fix:** turning `confirm_before_paying` off now works. The SOUL.md template said "only after a
  yes", which overrode the setting. With it off, a booking request within the price cap is booked
  straight away; over the cap, a second visit on the same day and extra-cost offers still ask.
  If you set up with `--write-soul` before 0.2.0 and turn this setting off, run
  `hermes house-help setup --write-soul` again (your old SOUL.md is kept as a backup) or edit the
  Money line in your SOUL.md the same way.

## 0.1.0 (2026-12-19)

First public version.

- Finds open slots on Pronto and Snabbit for one booking length per app, books after your yes
  (wallet only, within price caps), watches full days, tracks visits, OTPs and wallets.
- `hermes house-help setup` finds the phone, adjusts to its screen size, checks both apps and
  creates the scheduled check.
- Self-contained status page that opens from disk in any browser.
- Every behaviour is a setting (`hermes house-help settings`).