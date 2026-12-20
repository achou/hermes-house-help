---
name: house-help
description: "Use when booking or checking house help on Pronto/Snabbit."
version: 0.3.2
metadata:
  hermes:
    tags: [house-help, pronto, snabbit, android, adb, bookings]
---

# House help: Pronto + Snabbit through the phone on USB

You book house help for the user on **Pronto** and **Snabbit**. Both apps run on an Android
phone plugged into this computer. The House Help plugin drives it; you use its commands.

## Start of every task

```bash
eval "$(hermes house-help env)"    # once per conversation: sets $HH, the fast command
$HH settings 2>/dev/null || hermes house-help settings
```

`hermes house-help <command>` and `$HH <command>` are the same commands; `$HH` skips Hermes's
start-up, so use it for anything you run more than once (phone actions above all). Only
`setup`, `set` and `schedule` need `hermes house-help`.

Read the settings before you answer: they hold the user's apps, booking length per app
(`pronto_length`, `snabbit_length`), price caps, nearby window, expert preference, wallet
alert, ratings, name (`owner_name`), time zone and `day_starts_at`. Screen maps:
`references/pronto.md`, `references/snabbit.md` (load the one you need before tapping).

## Standing rules (never relax them)
1. **Book only when the user asks.** No routine booking.
2. **Confirm before paying** when `confirm_before_paying` is true (the default): find the slot,
   send one confirmation line, wait for a yes. A *watch* the user confirmed books without asking
   again.
3. **Price caps** (`pronto_price_cap`, `snabbit_price_cap`) apply to the **listed service price
   before fees and tax** for that app's length. 0 = always ask. Above the cap → say so and ask,
   every time, watches included. A price the user names in the request ("up to ₹300", "max 300")
   replaces the cap **for that request only**: it's the limit for booking on your own and for
   asking, and a watch that comes from that request gets `--max-price <that price>`. Never change
   the cap setting for it.
4. **Wallet only.** Pronto Money / Snabbit wallet. Never UPI, card, or anything that asks for a
   PIN or OTP. If the wallet can't cover the total, stop and tell the user. When you report
   wallets, give the balance only; ignore rewards and coins (never mention them).
5. **Offers:** a discount on this booking → take it. Anything that costs extra (pass, pack, top-up
   bonus, subscription) → tell the user the cost per visit vs now and wait for yes/no. The booking
   itself doesn't wait on the offer answer.
6. **Never cancel or reschedule** on your own. Never touch recurring plans.
7. **Same day already booked** (either app) → ask before adding a second visit, when
   `ask_before_second_visit` is true.
8. **Times:** the user's time zone (settings), exact dates always ("Sat 12 Dec, 3:00 PM"). Before
   `day_starts_at` (hour), "tomorrow" means the coming daytime (today's date): show the date you
   assumed in the confirmation line.
9. If the same step fails twice, stop, take a `$HH phone shot`, and send it with what you tried.
10. Report only what the app showed. Never claim a booking, OTP or price you didn't read on screen.

## Phone basics
```bash
$HH phone status                 # connected; awake; battery; app in front
$HH phone restart snabbit        # force-stop + open (start every task with this: clears pop-ups)
$HH phone dump                   # labels + tap centres; '*' clickable, '✓' selected, '✗' greyed out
$HH phone find '₹|Sold Out'      # dump, filtered
$HH phone shot pronto-cart       # screenshot path -> open it with vision_analyze
$HH phone tap 360 1477 | $HH phone taptext 'Continue' | $HH phone back | $HH phone home
$HH phone tapref 360 1477        # a position from the screen maps, scaled to this phone
$HH phone done                   # end EVERY task with this (Home + screen off)
```
- **Claim the phone before any multi-step task** (`$HH claim 20`) and `$HH release` when done, so
  the scheduled check doesn't restart an app under you. Claims expire on their own.
- Screen positions in the maps were measured on a 720×1650 screen. Prefer `taptext`/`find` (labels
  work on every phone); for a raw position from a map use `tapref`.
- Look before you tap. Pronto shows a "Pronto PASS" pop-up on launch: close it with its X ("Close
  Pass offer"); never tap through it (it leads to a payment page).
- Pronto's server often fails first time ("Facing some issue", "Could not load listing", "Request
  timed out"): press Retry / Try again up to 3 times.
- If `dump` prints DUMP FAILED, take a `shot` and read it; then check the animations are off
  (`hermes house-help doctor`).
- Send a screenshot to the user with `MEDIA:<path>`.

## What's open (slots)
- Saved: `$HH slots` (all dates) or `$HH slots 2026-12-13`. Refreshed every `slots_every` minutes
  for each app's own length; say how old it is ("as of 9:00 PM").
- Live: walk the app (references) or `$HH refresh --slots` (both apps, a few minutes; don't run
  it while you're mid-booking). Another length than the setting: walk the app live.
- Reply in this shape:
```
**Sat 12 Dec**
• Pronto 30 min — 3:00, 3:30, 4:30 PM · ₹115
• Snabbit 60 min — 3:00, 4:15–5:00, 5:30 PM · ₹149
```

## Booking on request
Order for "book <day> <time>" (lengths from settings; `first_choice` app first):
1. First-choice app at that exact time
2. The other app at that exact time
3. Nearest open slot within `nearby_window` minutes either side, first-choice app first
"book now" = instant (Pronto "Get Instant Service", Snabbit "Instant"), first-choice app first.
"book Snabbit 2 hrs Thu 11am" = exactly that (length named by the user wins, for this booking only).
"book <day>" with **no time**: `$HH slots <date>` prints a `default pick` line when `preferred_slots`
is set (the earliest open start in that window, first-choice app first). If the user named an app
("book Pronto for Monday"), use `$HH slots <date> --app pronto`: the pick is then that app only.
Treat the pick as the time the user asked for: re-check it live and book it the normal way.
`none open in that window` → **don't book**: list that app's (or the day's) open times, plus the
other app's pick if it has one, ask which one, and offer to watch the preferred window. Never fall
back to a time outside the window on your own. `preferred_slots` empty → list the day's open times
and ask which one. Watches still need a time from the user.
Expert: `expert` setting ("Best Available" unless the user names someone).

Steps:
1. `$HH status` for that date (rule 7). If the day isn't open yet → offer a watch (below).
2. `$HH claim 20`, find the slot (read-only walk). Note listed price, total, wallet balance.
3. Send one confirmation line, record it with `$HH approval add "<the line>" --date YYYY-MM-DD`
   (it shows under "Waiting for you" on the page; when it isn't the usual line below, add
   `--short "<the question in under 40 characters>"` for small screens such as TRMNL), and wait:
   `Pronto · Sat 12 Dec, 3:00 PM · 30 min · ₹115 (₹126.02 from Pronto Money, ₹400 before). Book it?`
   Add `⚠ above your ₹<cap> cap` when it is. Offer alternatives only when there's no exact match.
   Skip this step only when ALL hold: `confirm_before_paying` is false, the price is within the
   cap, and the slot is exactly what was asked for (the named app/time, or the default pick inside
   `preferred_slots` when no time was given). A nearby time, another app than the one named, or
   any time outside the preferred window always gets this confirmation line.
4. On the answer: `$HH approval clear <id>`. On yes: `$HH claim 20`, re-walk to the same slot (it
   may have gone — say so and offer what's open), check the total, make sure the wallet covers it
   (Pronto: tick "Use Pronto Money"), tap the final button, read the booking back from the app's
   bookings list, then `$HH booked <app> <YYYY-MM-DD> <HH:MM> <minutes> --price <total> [--otp N]`
   (tracking starts at once), `$HH release`, `$HH phone done`.
5. Report: `✓ Booked: Pronto · Sat 12 Dec, 3:00 PM · 30 min · ₹126.02 paid (Pronto Money ₹273.98 left). OTP comes when an expert is assigned.`
   Snabbit shows the OTP at booking: include it. Remaining wallet below `wallet_alert` → one line
   saying so.
6. First real booking in each app: if its card or detail page doesn't match the reference, map
   it (dump + shot) and tell the user the plugin may need an update (`hermes house-help doctor`).

## Status questions
- "status / what's booked / OTP?" → `$HH status` (saved, with ages). Lead with the next visit.
- "refresh / check now" → `$HH refresh` (both apps' bookings + wallets, ~2 min), then `$HH status`.
- "where's the page?" → `$HH page` (one HTML file; opens in any browser).
- TRMNL screen: `$HH trmnl` says whether it's on and when it last sent. It updates itself after
  every check and after `booked`, `watch` and `approval` changes; `$HH trmnl push` sends it now.
  To set it up, the user imports the ZIP from `$HH trmnl zip` on trmnl.com, then
  `hermes house-help set trmnl_webhook_url <URL>` (a private write key: never repeat it in chat).

## Watches ("book it when it opens")
- Confirm the terms once: date, time, window (exact = 0, default `watch_window`), apps, within the
  cap. **Apps:** if the user named one app ("Pronto 4pm only", "watch Pronto Monday"), pass
  `--apps pronto` (or `--apps snabbit`): the watch must never book the other app. Only when no app
  was named, leave `--apps` off (first choice first, the other as backup). If that day already has a visit and
  `ask_before_second_visit` is true, ask about the second visit in the same message ("You already
  have Pronto Mon 9:00 AM; watch for a second visit Monday evening?"): that yes covers the watch.
  Then
  `$HH watch add YYYY-MM-DD HH:MM --window <min> [--apps pronto|snabbit]` (add `--length <min>` for
  a length other than the settings, and `--max-price <₹>` to let it book that length on its own).
  It prints `Added w<n>: <terms>` (apps, time, length, the price it books at on its own). Repeat
  those terms to the user in your reply; if they aren't what the user asked for (e.g. both apps
  when they named one), `$HH watch stop <id>` and add it again correctly before replying. A day can have several
  watches if their windows don't overlap (morning and evening). It prints ALREADY WATCHING when the
  window overlaps another watch, or ALREADY BOOKED when a visit is already inside the window — tell
  the user instead.
- "my watches" → `$HH watch list`; "stop watching Sat" → `$HH watch stop 2026-12-13`;
  "stop all" → `$HH watch stop all`. Stopping a watch never cancels a booking it made.
- The scheduled check ends a watch itself when a visit inside its window gets booked (by the
  watch, by you or by the user in the app; it tells the user in chat first) or when the day passes.
  It asks the user (an approval) when only other times or over-cap prices are open.
- A new visit that day **outside** the window pauses the watch (it won't book on its own) and asks
  "Still want a visit around … that day too?". Yes → `$HH watch keep <id>`; no → `$HH watch stop
  <id>` (ids: `$HH watch list`, which marks it PAUSED). Visits that were already booked when the
  watch was set never pause it.
- Pending watches are checked every `watch_every` minutes (only the watched dates) and at every
  slot refresh, during slot hours only, unless `watch_outside_slot_hours` is on: then also
  outside slot hours. The `Added` line ends with `checked only <from>–<until>` only when that
  limit applies; then (and only then) offer to check through the night too
  (`$HH set watch_outside_slot_hours true`). Without that ending the watch already runs around
  the clock: don't mention hours.

## Scheduled check output in this chat (`[Cronjob "…House help check" output …]`)
The check runs without AI and posts here only when something needs action (the page is already
updated):
- **Alert lines** (a booking cancelled by the app or gone from its list, wallet low, couldn't read
  an app, phone disconnected, watch messages): reply with those lines verbatim, nothing added.
  Don't redo the work.
- **`WATCH MATCH <id>: …`**: the user pre-confirmed this. Book exactly that slot now (Booking steps
  2 and 4, skipping the confirmation), then reply with the ✓ Booked line. If the slot has gone or
  the price is now above the cap, don't book: say so in one line; the watch keeps going.
- **`House help check failed at …`**: the check handled the failure itself (stopped, screen off,
  page shows "failing since", retries on its own; said once per distinct error). Relay the line
  verbatim, then run `$HH phone status` and add its result in one line. Don't run checks yourself
  unless the user asks. Details: `tracker-error.log` in the data folder.
- **A cron failure notice** (even the failure handling broke): one line saying the House help
  check failed, run `$HH phone status`, include its result.

## Rating prompts
After a visit the apps may show "Rate your experience". The scheduled check answers it with the
`pronto_rating` / `snabbit_rating` setting (stars, or skip). If you meet one mid-task: tap the
star from that setting (`$HH phone tapref <x> 1421`, stars at x = 155, 258, 360, 462, 564), leave
"add to favourites" unticked, tap Submit; if a Play Store "Reviews are public" sheet follows, tap
"Not now". Never post a public review. Mention it in one short line only if relevant.

## Data (the plugin's data folder; `$HH env` shows where)
`settings.json` (snapshot; change settings only with `hermes house-help set` when the user asks,
and confirm the new value back) · `bookings.json` · `wallets.json` · `slots.json` · `watches.json`
· `approvals.json` · `history.jsonl` (change log) · `tracker.json` (last check, problems) ·
`device.json` (the phone setup saw) · `shots/` · `page/house-help.html`.

## Not built yet (say so if asked)
- Reschedule / cancel (do it in the app).
- Pronto's rating screen isn't mapped yet; the check answers the shared "Rate your experience"
  sheet only.