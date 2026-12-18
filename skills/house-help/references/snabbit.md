# Snabbit (`com.snabbit.customer`, app 5.9.0) — screen map

Mapped on a 720×1650 screen. Prefer `$HH phone find` / `taptext`; tap a map position with
`$HH phone tapref x y` (scaled to this phone). Every Snabbit screen seen so far is readable with
`dump` (labels sit in `content-desc`), so screenshots are rarely needed.

## Home (`$HH phone restart snabbit`)
- Top bar: the saved address chip, then two chips: **₹<balance> = wallet balance**,
  **₹<rewards> = rewards**. Read the wallet from the first ₹ chip. Ignore rewards: never report or
  mention them.
- "Book a House Help" with two cards: **Schedule | from <Tomorrow / 13 Dec>** [139,835] and
  **Instant | Sold Out / available** [481,835]. The "from" label moves as slots open and sell out.
- Offer cards (passes, savings) may appear: anything that costs extra needs the user's yes.
- Bottom nav: Home [218,1464], **My Bookings** [360,1464], Profile [502,1464].

## My Bookings
- One card per booking: `<Today / 5 Dec>, 01:45 PM | 60 min x 1 visit | House Help | <status>`.
  Statuses seen: Completed, Cancelled. Upcoming ones sit at the top. Tap a card for details (OTP,
  expert, cancel/reschedule).

## Schedule flow (read-only until the last button)
1. Home → Schedule card. Date tabs: **Today** [132,230], **Tomorrow** [360,230], next day by name
   [588,230] (3 days shown). A fully sold-out date's tab is `enabled=false`.
2. Expert preference row: "Best Available" (default) or the user's favourites. Use the `expert`
   setting; leave Best Available unless the user names someone.
3. **Select Duration**: `60 min` [146,513], `90 min` [343,513], `2 hrs` [540,513], `2.5 hrs`
   [670,513]. Each shows `₹<price> | ₹<list price>` or `Sold Out`. Seen on 11 Dec 2026: 60 min
   ₹149 (list ₹199, with a pass discount), 90 min ₹224 (₹299), 2 hrs ₹298 (₹499).
   If every duration is Sold Out the screen offers "Notify me" — do not tap it.
4. **Select Start Time**: period tabs Morning [150,765] / Afternoon [360,765] / Evening [570,765],
   then ONE scrolling grid of 15-minute buttons for the whole day (`3:00 PM`, `3:15 PM | Sold Out`,
   …; sold-out ones are `enabled=false`). Rows at y=900, 1047, 1195, 1316; columns x=128, 283,
   437, 591. The period tabs don't filter reliably: scroll to the top, then read and swipe up
   (1300→950) until no new times appear (`apps.Snabbit._times_for_day` does this).
5. Tap a time, then **Continue** [360,1477] → cart.

## Cart (the last screen before money moves)
- First visit may show an "Introducing Cart" pop-up → tap "Alright, got it" [360,791].
- Bill Summary seen for 60 min: House Help Service ₹149.00, Expert Mobility Fee ₹5.00, Platform
  ₹0.00, Govt. Tax ₹7.70, **Total Amount ₹161.70**, then "Wallet | Remaining Balance ₹<after>
  -₹161.70", **To Pay ₹0.00**. The wallet is applied automatically.
- **"Confirm Booking" [360,1472] books AND pays from the wallet in one tap.** Only tap it after
  the user's yes (or a confirmed watch). If "To Pay" is above ₹0.00, the wallet is short: stop.
- To leave without booking: back twice (cart → schedule → home). Check My Bookings afterwards.

## Rating sheet (after a finished visit)
- "Rate your experience" over the home screen: Skip, the visit's date and time, 5 stars at
  y≈1421, x = 155/258/360/462/564, an "add to favourite" tick box, **Submit** [360,1473]. A Play
  Store "Reviews are public" sheet can follow: "Not now" [190,1444]. The scheduled check answers it
  from `snabbit_rating`; never tick favourites, never post a public review.