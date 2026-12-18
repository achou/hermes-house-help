# Pronto (`com.company.pronto`, app 1.6.2) — screen map

Mapped on a 720×1650 screen with the phone's animations off (Developer options: window,
transition and animator scale = 0; setup turns them off and the plugin keeps them off). With
animations on, `uiautomator dump` fails on most Pronto screens ("could not get idle state").
Positions below are from that screen: prefer `$HH phone taptext` / `find`, or tap a map position
with `$HH phone tapref x y` (scaled to this phone). The plugin's `apps.py` (class Pronto)
automates the read-only parts.

## Dangers
- **Pass pop-up on launch:** bottom sheet "Pronto Pass cards" with visit packs and prices, close
  button **"Close Pass offer"** ~[673,651]. Close it with that X; never tap through it (its "Buy
  Pass Now" opens a payment page; leave with back → "Yes, exit"). Buying a pass is an extra-cost
  offer: ask the user first.
- **Flaky server:** "Facing some issue at our end" + Retry, "Could not load listing" + Try again,
  "Request timed out" + Try again. Retry up to 3 times (`apps.settle()` does this).
- **Wallet is opt-in at checkout:** the cart's "Use Pronto Money" checkbox is unticked by default.
  Tick it every time; if anything is left to pay by UPI/card, stop (wallet short).

## Home
- Top bar: the saved address, then **₹<balance> = Pronto Money** [475,121] and **₹<rewards>**
  [566,121] (they load a second or two after the rest).
- Buttons: **Get Instant Service** [128,608], **Schedule for Later** [362,608], Service on
  Auto-repeat [593,608]. Service cards: Hourly Service, Deep Clean Bathroom, Car Surface Cleaning.
  A "Rate Service, <date> · Hourly Service" card can float over the cards (it swallowed a tap on
  Hourly Service): use Schedule for Later.
- Bottom nav: Home [141,1483], **Bookings** [360,1483], **Money** [578,1483].

## Schedule for later (the slot screen; dumps fully)
- Date radios at y≈176: **Today** [106], **Tomorrow** [283], next two days by weekday name [460],
  [636] — 4 dates. A date with nothing left is `enabled=false` (✗ in `find`) and can't be selected;
  tapping it leaves the previous date selected, so check `selected` (✓) after tapping.
- Length radios at y≈392: `0.5 hr, ₹<price>, ₹<list price>` [124], `1 hr, …` [300],
  `1.5 hr, …` [476], `2 hr, …` [636]. 0.5 hr is selected by default; tap the user's length.
  Seen on 11 Dec 2026: 0.5 hr ₹115 (₹125), 1 hr ₹209 (₹250), 1.5 hr ₹314 (₹375), 2 hr ₹418 (₹500).
- Service start time: period tabs **Morning** [153,574], **Afternoon** [360,574], **Evening**
  [566,574]; then "Standard slots" and time radios (`3:00 pm`, `3:30 pm`, …) from y≈752, 4 per row
  (x≈133/284/435/586). An empty period shows **FULLY BOOKED** and "More slots open between 7–11 AM
  on the same day. Instant slots become available throughout the day."
- Note on screen: "Professionals arrive within 30 minutes of the selected slot."
- **Add to cart** [360,1395] → cart: bill, "Use Pronto Money", the pay/confirm button. The final
  button is the only tap that spends money: only after the user's yes (or a confirmed watch).
  Seen: checkout total for 30 min ₹126.02 (₹115 + fees and tax).

## Older route (works too): Hourly Service card → cart
- Hourly Service page: 30 mins Add [123,1053]; 60 mins [333,1053]; 90 mins [543,1053]; 120 mins
  [690,1053]. Add → "1 services | Go to cart" [544,1395] → cart (slow, may time out → Try again
  [360,836]) → "Select booking time" [360,1487] → date/period/slot sheet.
- To leave without booking: close the sheet (back), minus ~[539,449] empties the cart, back out;
  then Bookings → Upcoming should show nothing new.

## Bookings tab
- Loads in two steps (tab bar first, list a few seconds later). Then: a "Recurring" section (the
  user's recurring plans, if any — leave them alone), "Booking Schedule" with **Upcoming**
  [200,229] / **Previous** [520,229] tabs, "No bookings found" when empty.
- The plugin reads date/time/length/OTP from the upcoming card text generically. If a real card
  doesn't match, map it (dump + shot) and tell the user what differs.

## Money tab
- Pronto Money balance (same number as the home top bar; ignore rewards, never report them).