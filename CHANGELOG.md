# Changelog

## 0.3.4 (2026-12-20)

- **TRMNL: the next visit looks the same before and during it, and never wraps.** In every layout:
  the status ("Next · Today, Sun 20 Dec" or "In progress"), the app and length, "Starts at" or
  "Ends at", then the time and the OTP side by side, as big as each layout allows. With no OTP yet
  the box says "NA" at the same size. The time and OTP never wrap: House Help sets their size per
  layout and device (TRMNL X and the original TRMNL), measured for the widest case. On the original
  TRMNL's quadrant the app and length line is left out to make room.
- New payload keys `next.clock`, `next.ampm`, `next.state` and `next.detail`; `next.time_note` is now
  "Starts at" before a visit.
- Paste all five new `trmnl/*.liquid` files (`shared.liquid` too) into your House Help plugin's
  markup on trmnl.com, or import a fresh `hermes house-help trmnl zip`.
## 0.3.3 (2026-12-20)

- **TRMNL: a visit in progress reads better.** "Ends at" is now a small label above the time, so
  the big time ("3:39 PM") stays on one line in every layout instead of wrapping. The OTP box is
  labelled "End OTP" while it shows the code that ends the visit, and "OTP" before the visit.
- The check-out OTP is now called "End OTP" in status and on the page too.
- New payload keys `next.time_note` and `next.otp_label`. TRMNL doesn't update a plugin's markup
  on its own: paste the four new `trmnl/*.liquid` files into your House Help plugin's markup on
  trmnl.com (or import a fresh `hermes house-help trmnl zip`). Until you do, the old markup shows
  the end time without "Ends at" and the box still says "OTP".
## 0.3.2 (2026-12-20)

- **Fix: a visit in progress showed its end time as the start time.** Snabbit's screen for a
  running visit says "Ends at 3:39 PM"; House Help read that as the visit moving to 3:39 PM. It now
  keeps the booked start and shows "ends at 3:39 PM" in status, on the page and on the TRMNL
  (where the time reads "Ends at 3:39 PM" under "Now"), and treats the visit as over at that time.
- **Check-out OTP.** While a visit is in progress Snabbit shows a check-out OTP, one digit per box.
  House Help now reads it and shows it instead of the start OTP until the visit ends ("Check-out
  OTP" in status and on the page; the TRMNL shows it under "OTP"). OTPs shown one digit per box
  are read before a visit too.
## 0.3.1 (2026-12-19)

- **TRMNL quadrant, simpler and bigger.** A quarter of a mashup now shows only the next visit
  (day, date, time, app, length) with its OTP, and the first question waiting for your OK, in
  large type so you can read it across the room. More than one question shows "+N more waiting".
  With no visit and nothing waiting it says so. Watches, later visits and open times are gone from
  the quadrant (the full layout still has them all).
- TRMNL doesn't update a plugin's markup on its own: paste the new `trmnl/quadrant.liquid` into
  your House Help plugin's Quadrant markup on trmnl.com. The data House Help sends hasn't changed,
  so the 0.3.0 markup keeps working until you do.

## 0.3.0 (2026-12-19)

- **TRMNL e-ink screens.** House Help can keep a TRMNL up to date: next visit and OTP, questions
  waiting for you, watches, open slots and wallets, in all four layouts (full, both halves,
  quadrant). Import the plugin from `hermes house-help trmnl zip`, then set `trmnl_webhook_url`.
  It sends after every scheduled check and after the agent books, changes a watch or asks you
  something, only when something changed, at most once every five minutes. See "Show it on a
  TRMNL" in the README.
- New setting `trmnl_webhook_url` and command `hermes house-help trmnl [status|push|data|zip]`.
- `approval add --short` lets the agent give a question in a few words for small screens; watch
  questions from the scheduled check get one automatically.

## 0.2.2 (2026-12-19)

- **Fix:** the agent no longer offers to "run the watch through the night" when your slot hours
  already cover the whole day (0–24, the default). A watch's terms end with
  `checked only <from>–<until>` only when slot hours really limit it, and only then does the
  agent offer `watch_outside_slot_hours`.
- A price you name in a request ("book Pronto 1 hr at 4 up to ₹300") replaces the price cap for
  that request only, including a watch that comes from it. Your cap setting doesn't change.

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