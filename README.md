# <img src="assets/icon.svg" width="40" align="top" alt=""> House Help for Hermes

*Book Pronto and Snabbit house help from your Hermes agent.*

A [Hermes Agent](https://github.com/NousResearch/hermes-agent) plugin that books house help on
**Pronto** and **Snabbit** for you, by driving an old Android phone plugged into your computer.

## Why

Booking house help through the apps takes more effort than it should:

- **Too many taps.** Every booking starts with closing pop-ups for passes and promotions, then
  several more taps before you can even see which slots are open.
- **No booking far ahead.** Each day opens for booking only 2–3 days in advance, so you have to
  remember to keep checking until the day you want opens. A watch does the remembering and the
  checking for you.
- **Repeat service doesn't help.** Pronto's service on repeat never shows any slots.
- **Slots open at random.** A slot can open at any time of day and be gone within minutes, so
  getting one means checking the apps again and again.
- **Notification overload.** The apps send a steady stream of offers, and the few updates that
  matter get lost among them.
- **Two apps, two places to look.** Bookings, OTPs and wallet balances are split across two
  apps. House Help puts them together on one simple, clean page.
- **Keeping the family in the loop.** You aren't always the one who answers the door when the helper
  arrives, and whoever does needs the visit's OTP. With House Help, anyone at home can ask the
  agent for the OTP and the visit details, for example on WhatsApp.

House Help checks the apps for you in the background. It books a slot when you say yes, and it
messages you only when something needs your attention. Every visit's details are also on one
simple page you can open on the computer it runs on.

I built this for fun, to solve a problem at home. It has helped with my particular pain point, so
I'm sharing what I learned in case it helps you too. It has been tested on only one old phone.

Here's hoping this repository becomes redundant once the apps get better.

## What it does

Ask your agent "what's open tomorrow afternoon?" or "book Saturday 3 PM", and it reads the apps,
tells you what it found, and books after you say yes. In the background it keeps track of your
upcoming visits, OTPs and wallet balances, watches for slots on days that are full, and writes a
simple status page you can open in your browser.

<p align="center">
  <img src="assets/screenshots/status-page.png" alt="The House Help status page: setup, wallets, a question waiting for you, the next visit with its OTP, a watch, upcoming visits, open slots and recent changes" width="860">
  <br><sub>The status page (demo data).</sub>
</p>

- **Finds open slots** in both apps (or just the one you use) for the booking length you chose
  for each app, with prices.
- **Books on request.** It finds the slot, shows you one confirmation line (app, date, time,
  length, price, wallet balance), and books only after you say yes.
- **Watches a full day.** "Book Saturday around 3 PM when something opens": once you confirm the
  terms, it books the first slot that opens within your time window and price cap, and asks you
  about anything outside them. A day can have more than one watch (morning and evening), and a
  watch works for a second visit on a day you've already booked. When a visit inside the window
  gets booked (by the watch, the agent or you), it tells you and stops watching. If you book a
  visit that day at another time, it pauses and asks whether you still want this one.
- **Tracks your visits.** Upcoming bookings, OTPs, expert, time changes and status, re-read
  often from an hour before a visit until a while after it ends.
- **Watches your wallets.** Tells you once when a wallet drops below your alert amount.
- **Messages you only when you need to act:** a booking the app cancelled, a low wallet, a watch
  that needs your answer, or checks that keep failing. Everything else goes on the status page.
- **Rates finished visits** when an app asks, with the stars you set (5 by default). Never adds
  the expert to favourites, never posts a public review.
- **Status page:** one HTML file on your computer. Open it in any browser; reload it to see the
  latest check.

## What it never does

- Pay by UPI, card or anything that asks for a PIN or OTP. It pays only from the in-app wallets
  (Pronto Money, Snabbit wallet).
- Book without your yes, except a watch you confirmed, and only within your price cap.
- Buy passes, packs, subscriptions or other extra-cost offers without asking you.
- Cancel or reschedule a booking, or touch recurring plans.
- Post a public review.

## How it works

The plugin talks to the phone over USB with `adb`. It opens the apps, reads what's on screen
(Android's `uiautomator` screen dump), taps, scrolls and takes screenshots, the way you would.

A scheduled check runs in the background **without any AI model** (no model cost). It has three
intervals, all settings:

- **Bookings check** (every 15 minutes by default): if a booking is in its tracking window (from
  60 minutes before it starts until 180 minutes after it ends, also settings), it pulls that
  booking's details and updates the page straight away: time, OTP, expert, status. With no
  booking in its window, it ends without touching the phone.
- **Slot refresh** (every hour by default, during your slot hours): reads every date's open slots
  for your booking length in each app, plus the bookings list and wallets, then checks your
  watches.
- **Watch check** (every 15 minutes by default, only while a watch is pending): reads just the
  watched dates, so it's much quicker than a slot refresh. It runs during slot hours (the whole
  day by default), and outside them too if you turn on `watch_outside_slot_hours`.

Pulling a tracked booking's details always comes first. A slot refresh or watch check starts with
it, and if a bookings check falls due while slots are still being read, the refresh pauses,
re-reads the booking, then carries on. The AI model is used only when you chat with the agent,
or when a watch finds a slot to book.

## What you need

- **Hermes Agent 1.0.4 or newer on macOS or Linux.** Windows is not supported.
- **A computer that stays on, with Hermes running all the time.** Scheduled checks run inside
  Hermes, so keep the gateway service running (`hermes gateway install`) or Hermes Desktop open.
- **An old Android phone** that stays plugged into that computer by USB (it charges there):
  - Pronto, Snabbit or both installed and signed in, with money in each wallet.
  - **Use the accounts you already have.** You don't need new ones. On the old phone, open each
    app, enter the mobile number you already use, and type in the OTP the app sends to it. The
    apps let the same account stay signed in on more than one phone, so they keep working on your
    own phone as usual, with the same bookings and wallet balance on both.
  - **No SIM card needed.** The OTP arrives by SMS on your usual phone. The old phone only needs
    an internet connection; Wi-Fi is fine.
  - **No screen lock** (no PIN, pattern or fingerprint). The plugin has to wake the phone on its
    own. Keep the phone at home; anyone holding it can use your app accounts.
  - USB debugging turned on (steps below).
- **adb** on the computer:
  - Debian, Ubuntu and other Debian-based Linux: `sudo apt install adb`
  - macOS: `brew install android-platform-tools`
- Pronto and Snabbit work in some Indian cities only. Prices are in ₹.

## Install with your Hermes agent (easiest)

Send your Hermes agent this message:

> Install the House Help plugin from https://github.com/achou/hermes-house-help and set it up.
> Follow the "Instructions for AI agents" section of its README.

It will ask you a few questions (which apps, booking length for each, price caps), walk you
through the phone steps it can't do itself (USB debugging, tapping **Allow**), and tell you when
it's done.

## Install by hand

### 1. Prepare the phone

1. Open **Settings → About phone** and tap **Build number** 7 times (on Xiaomi: **MIUI version**
   or **OS version**). This turns on Developer options.
2. Open **Developer options** and turn on **USB debugging**.
   - **Xiaomi phones:** also turn on **USB debugging (Security settings)**, or taps from the
     computer are ignored. Xiaomi may ask you to sign in to a Mi account first.
3. Remove the screen lock (**Settings → Lock screen**, set to None or Swipe).
4. Connect the phone to the computer with a **data** USB cable (some cables only charge).
5. On the phone, tap **Allow** on "Allow USB debugging?" and tick "Always allow from this
   computer".
6. Check on the computer: `adb devices` should list the phone as `device` (not `unauthorized`).

### 2. Create an agent for it (recommended)

A dedicated agent keeps House Help's chat, schedule and data separate from your other agents.

- **Hermes Desktop:** click **New agent**, name it `househelp`, title it **House Help**.
- **Terminal:**
  ```bash
  hermes profile create househelp --clone --description "Books house help on Pronto and Snabbit"
  ```

The commands below use `-p househelp`. To install into your main agent instead, leave
`-p househelp` out.

### 3. Install the plugin

```bash
hermes -p househelp plugins install https://github.com/achou/hermes-house-help --enable
```

### 4. Run setup

```bash
hermes -p househelp house-help setup
```

Setup asks for your choices, then:

1. Finds the phone. If several are connected, asks which one to use.
2. Reads the phone's model, Android version and screen size, and adjusts every swipe, tap and
   screen region to that screen.
3. Checks the computer is allowed to tap on the phone.
4. Turns the phone's animations off (screens can't be read while they animate).
5. Opens each app without booking anything: checks you're logged in, the wallet can be read, your
   booking length is offered, and its price against your cap.
6. Saves all of this for that phone.
7. Creates the scheduled check and writes the first status page.
8. Gives the agent its instructions (`SOUL.md`), if you agree.

<p align="center">
  <img src="assets/screenshots/setup.png" alt="Example output of hermes house-help setup: every check OK, ending with SETUP COMPLETE" width="860">
  <br><sub>Example setup output on a phone with a bigger screen.</sub>
</p>

Run it again any time; for example after changing phones. If the phone changes and you don't,
checks stop and tell you to re-run setup.

### 5. Start using it

Open the agent's chat and try:

- "What's open tomorrow?"
- "Book Pronto Saturday 3 PM"
- "Book now"
- "Watch Sunday around 4 PM, book it when something opens"
- "What's my OTP?" / "Status"
- "Refresh"

## Settings

Every behaviour is a setting, and the defaults below work for most people.
See them all with `hermes house-help settings`. Change one with
`hermes house-help set <name> <value>`, with `hermes plugins config house-help`, or in Hermes
Desktop under **Settings → Plugins → House Help**.

### Apps and booking

| Setting | Default | What it does |
|---|---|---|
| `pronto` | `true` | Use Pronto. Set `false` if you don't use it; the page shows it as "not configured". |
| `snabbit` | `true` | Use Snabbit. Same. |
| `first_choice` | `pronto` | Which app to try first when both have a slot. |
| `pronto_length` | `60` | Pronto booking length in minutes: `30`, `60`, `90` or `120`. |
| `snabbit_length` | `60` | Snabbit booking length in minutes: `60`, `90`, `120` or `150`. |
| `pronto_price_cap` | `250` | Highest listed price (₹, before fees and tax) for your Pronto length. `0` = always ask. |
| `snabbit_price_cap` | `250` | Same for Snabbit. |
| `nearby_window` | `60` | When the exact time you asked for isn't open, how far either side (minutes) to look. |
| `watch_window` | `60` | Default time window (± minutes) for a new watch. |
| `expert` | `Best Available` | Expert preference when booking. |
| `ask_before_second_visit` | `true` | Ask before booking a second visit on a day that already has one. Also: when you book another visit on a watched day, outside the watch's window, the watch pauses and asks whether you still want it. Off = it keeps watching. |
| `confirm_before_paying` | `true` | Ask before every booking. Watches you confirmed still book on their own. Off: a booking that is exactly what you asked for (your named time, or your preferred-slot pick when you give no time) and within the price cap is booked straight away. A nearby time, another app, a time outside your preferred slots, a price over the cap, a second visit on the same day and extra-cost offers still ask. |

Only one length per app is refreshed in the background, which keeps the phone's work short. You
can still ask for another length for one booking ("book Snabbit 2 hours Saturday"); the agent
checks that one live. If you change a length, check its price cap too: `hermes house-help doctor`
warns when the listed price is above it.

### Money

| Setting | Default | What it does |
|---|---|---|
| `wallet_alert` | `500` | Tell you once when a wallet (either app) drops below this amount (₹). `0` = never. |

### Schedule

| Setting | Default | What it does |
|---|---|---|
| `slots_every` | `60` | Minutes between slot refreshes (every date, plus the bookings list and wallets): `15`, `30`, `60`, `120` or `180`. |
| `watch_every` | `15` | Minutes between watch checks (only the watched dates, only while a watch is pending): `10`, `15`, `20`, `30`, `60`, `120` or `180`. |
| `bookings_every` | `15` | Minutes between bookings checks (pull a tracked booking's details): `10`, `15`, `20`, `30` or `60`. |
| `slots_from` | `0` | Hour (0–23) slot refreshes start. |
| `slots_until` | `24` | Hour (1–24) slot refreshes stop. For example `7` and `23` for none at night. Bookings are checked at any hour. |
| `watch_outside_slot_hours` | `false` | While a watch is pending, keep checking its dates (every `watch_every` minutes) outside slot hours too. Off = watches are checked only during slot hours. |
| `track_before_start` | `60` | Start pulling a booking's details this many minutes before it starts. |
| `track_after_end` | `180` | Keep pulling them until this many minutes after it ends. |

How often the background job starts is worked out from these intervals and kept up to date for
you when you change one; it isn't a setting.

### Messages

The scheduled check posts into the agent's own chat (Bot Chat) only when there's something to
act on: a booking the app cancelled or that vanished from its list, a wallet below
`wallet_alert`, a watch that needs your answer, found a slot or is done, and checks that keep
failing.
Everything else (OTPs, time changes, status) is on the status page. There are no notification
settings; if you want something different, change the scheduled job's delivery with
`hermes cron edit` or ask your agent to.

### Phone

| Setting | Default | What it does |
|---|---|---|
| `phone_serial` | set by setup | Which phone to use, when more than one is connected. |
| `screen_off` | `true` | Turn the phone's screen off after each check. |
| `pronto_rating` | `5` | Stars to give when Pronto asks you to rate a finished visit (`1`–`5`), or `skip`. |
| `snabbit_rating` | `5` | Same for Snabbit. |

### You

| Setting | Default | What it does |
|---|---|---|
| `owner_name` | empty | Your name in messages. Empty = "you". |
| `timezone` | empty | Time zone such as `Asia/Kolkata`. Empty = the computer's. |
| `day_starts_at` | `0` | For night owls: before this hour, "tomorrow" means the coming daytime. For example `6`. |
| `preferred_slots` | empty | Times to highlight on the page, and the default time when you ask to book a day without naming one ("book Monday", "book Pronto for Monday"): the earliest open slot in this window, first-choice app first (or only the app you name). If nothing in the window is open, the agent asks instead of booking another time. For example `14:00-15:00`. |
| `page` | `true` | Write the status page. |
| `trmnl_webhook_url` | empty | Your TRMNL plugin's webhook URL. Empty = off. See "Show it on a TRMNL". |

## The status page

After every check the plugin rewrites one self-contained HTML file: your setup (each app's
booking length and price cap, or "not configured", and the two check intervals), next visit with
its OTP, upcoming visits, open slots, watches, questions waiting for you, wallets and recent
changes.

```bash
hermes -p househelp house-help page          # print where it is
hermes -p househelp house-help page --open   # open it in your browser
```

It lives in the agent's data folder, for example
`~/.hermes/profiles/househelp/plugin-data/house-help/page/house-help.html`. It doesn't reload
itself: reload it to see the latest check. The page only shows data; to check the apps now, ask the
agent or run `hermes house-help refresh`.

The page is a file on the computer that runs Hermes, not a website, so phones and other computers
can't open it on their own. For the rest of the family, connect your agent to a chat app they
already use (such as WhatsApp or iMessage) and let them ask it: "what's the OTP?", "when is the
next visit?"

**On your phone, with Tailscale (optional).** If the computer and your phone are on the same
[Tailscale](https://tailscale.com) network, Tailscale can serve the page to your own devices only:

```bash
sudo tailscale serve --bg --set-path /house-help "$(hermes -p househelp house-help page)"
```

Then open `https://<computer-name>.<your-tailnet>.ts.net/house-help` on your phone, with no slash
at the end; `tailscale serve status` shows the full address. Only devices on your tailnet can open
it. Don't use Tailscale Funnel for this: it would put your OTPs on the public internet. To stop
serving it: `sudo tailscale serve --https=443 --set-path=/house-help off`. Tested on Linux.

The page contains your OTPs and bookings. Keep it out of synced or shared folders.

## Show it on a TRMNL

If you have a [TRMNL](https://trmnl.com) e-ink screen, House Help can keep it up to date: next
visit and its OTP, questions waiting for you, watches, open slots and wallets. It works in all four
TRMNL layouts:

- **Quadrant** (a quarter of a mashup): only the next visit with its OTP and a question waiting for
  your OK, in large type ("+1 more waiting" when there are more). No watches or open times.
- **Half screen** (either way): the next visit and OTP, questions or watches, wallets. No open times.
- **Full screen**: everything on the status page. Five days of open slots, one line per app, with
  your preferred-time pick highlighted.

![House Help on a TRMNL X, full screen](assets/screenshots/trmnl-full.png)

It needs a private plugin, so your TRMNL needs the Developer edition (a one-time add-on from
TRMNL). Tested on a TRMNL X; the templates also fit the original TRMNL.

1. Make the plugin file: `hermes -p househelp house-help trmnl zip --out ~/Downloads`
2. On trmnl.com: **Plugins → Private Plugin → Import new**, and choose `house-help-trmnl.zip`.
   TRMNL creates the plugin and adds it to your playlist.
3. On the new plugin's page, copy its **Webhook URL**, then:
   `hermes -p househelp house-help set trmnl_webhook_url <the URL>`. That sends the screen at once.
4. Put it where you want it in your playlist: on its own or in a mashup.

After that it updates itself: at the end of every scheduled check, and right after the agent books,
adds or stops a watch, or asks you something. It sends only when something changed, and at most
once every five minutes (TRMNL takes 12 updates an hour). The screen then shows it at its next
refresh.

`hermes house-help trmnl` says whether it's on and when it last sent; `trmnl push` sends now;
`trmnl data` prints what it sends.

The webhook URL works like a password for that screen: anyone who has it can change what it shows.
What House Help sends (visits, OTPs, wallets, open slots) is stored on TRMNL's servers. To stop,
set `trmnl_webhook_url` to empty (`hermes house-help set trmnl_webhook_url ""`).

## Commands

```text
hermes house-help setup [--set NAME=VALUE ...] [--phone SERIAL] [--write-soul] [--yes] [--no-schedule]
hermes house-help doctor                  the same checks as setup; changes nothing
hermes house-help settings                every setting and its value
hermes house-help set NAME VALUE          change one setting
hermes house-help status                  upcoming visits, OTPs, wallets, watches, questions waiting
hermes house-help slots [YYYY-MM-DD]      open slots from the last refresh
hermes house-help refresh [--slots]       check the apps now (--slots: also refresh slots, a few minutes)
hermes house-help watch add YYYY-MM-DD HH:MM [--window MIN] [--apps pronto,snabbit] [--length MIN] [--max-price RS]
hermes house-help watch list
hermes house-help watch stop ID|YYYY-MM-DD|all
hermes house-help watch keep ID|YYYY-MM-DD        keep a watch that paused for another visit that day
hermes house-help page [--open]           where the status page is
hermes house-help trmnl [status|push|data|zip]   the TRMNL screen (see "Show it on a TRMNL")
hermes house-help schedule [--off]        create, update or remove the scheduled check
```

The agent also uses `hermes house-help phone ...` (open apps, read the screen, tap), `approval`,
`booked`, `claim`, `release` and `env` (a faster way to run these same commands) while it books.
You won't need those yourself.

## Safety, privacy and what it changes

Please read this before installing:

- **It controls a phone.** The plugin runs `adb` commands on the connected phone: opens Pronto and
  Snabbit, taps, scrolls, reads the screen, takes screenshots, presses Home and turns the screen
  off. It sets the phone's three animation scales to 0 and keeps them there.
- **It spends real money** from your app wallets: only after your yes or under a watch you
  confirmed, and only within your price caps.
- **It stores your data on your computer only:** bookings, OTPs, wallet balances, open slots, a
  history of changes and phone screenshots (the newest 300), in the agent's
  `plugin-data/house-help/` folder. The plugin sends nothing over the network and has no
  telemetry, except to your own TRMNL screen if you set one up (see "Show it on a TRMNL"). When you chat with the agent, your AI model provider sees what the agent reads, as
  with anything else you ask Hermes.
- **It runs in the background:** one scheduled job (no AI model), every 15 minutes with the
  default intervals. It only touches the phone for a slot refresh or a booking it's tracking.
- **It adds files to your agent:** the scheduled job, a one-line script `scripts/house-help-tick.sh`
  that starts it, and the agent's `SOUL.md` if you let setup write it.
- **The phone has no screen lock** and is logged in to your accounts. Keep it at home.

## Known limitations

- Tested only on one old phone (Android 13, 720×1650 screen) with Pronto 1.6.2 and Snabbit
  5.9.0. Setup adjusts to other screen sizes, but other phones may lay the apps out differently.
- An app update can change its screens; you'll see "couldn't read Pronto/Snabbit" in chat and on
  the page. Fixing it means updating the readers in `house_help/apps.py` and the screen maps in
  `skills/house-help/references/`.
- No cancelling or rescheduling yet. Do that in the app.
- One phone per agent, one account per app.
- Some phones get warm doing frequent checks. Raise `slots_every` or `watch_every` if yours does.
- Pronto's own rating screen isn't mapped yet; ratings work where the app shows the shared "Rate
  your experience" sheet.

## Coming next

- **More than one booking length per app.** Refresh slots for several lengths at once, for
  example both 30 minutes and 1 hour on Pronto.
- **Urban Company InstaHelp.** Support for a third app.

## Troubleshooting

| Problem | Fix |
|---|---|
| `adb devices` shows nothing | Use a data cable, turn USB debugging on, try another USB port. On Linux, install your distribution's Android udev rules (Debian/Ubuntu: `android-sdk-platform-tools-common`) and add yourself to the `plugdev` group. |
| Phone shows `unauthorized` | Unlock the phone and tap **Allow** on "Allow USB debugging?". |
| Taps do nothing (Xiaomi) | Turn on **USB debugging (Security settings)** in Developer options. |
| "Screen could not be read" | Run `hermes house-help setup` again; it turns the phone's animations off. |
| "Pronto is logged out" | Log in to the app on the phone, then `hermes house-help refresh`. |
| Page says checks look stopped | Hermes isn't running. Start it (`hermes gateway start`) and check `hermes cron list`. |
| Anything else | `hermes house-help doctor` runs every check without changing anything and says what's wrong. |

## Updating and removing

```bash
hermes -p househelp plugins update house-help
hermes -p househelp house-help schedule --off      # before removing: stop the scheduled check
hermes -p househelp plugins remove house-help
```

Your data in `plugin-data/house-help/` stays after an update or removal. Delete that folder
yourself if you want it gone.

## Instructions for AI agents

You were given this repository's link and asked to install House Help. Follow these steps in
order. Run every command yourself. Ask the user only for what's marked **ask**, and never type a
password, PIN or OTP for them.

1. **Check the computer.** `uname -s` must be `Linux` or `Darwin`; otherwise stop and say
   Windows isn't supported. `hermes --version` must be 1.0.4 or newer; otherwise ask the user to
   update Hermes first.
2. **Check adb.** Run `adb version`. If it's missing, install it: on macOS
   `brew install android-platform-tools`; on Debian-based Linux
   `sudo apt install adb` (**ask** before using sudo).
3. **Pick the agent to install into.**
   - If you are an agent created for house help, install into yourself: use your own profile
     name as `<agent>`. `hermes profile list` marks the active one.
   - Otherwise **ask** the user whether to create a dedicated agent (recommended) named
     `househelp`. If yes: `hermes profile create househelp --clone --description "Books house help
     on Pronto and Snabbit"`, and use `househelp` as `<agent>`.
4. **Install the plugin:**
   `hermes -p <agent> plugins install https://github.com/achou/hermes-house-help --enable --yes-deps`
5. **Ask** the user, in one message:
   - which apps they use (Pronto, Snabbit or both);
   - their booking length for each app (Pronto 30/60/90/120 min, Snabbit 60/90/120/150 min);
   - their price cap for each (listed price in ₹ before fees; 0 = always ask);
   - the wallet alert amount (default ₹500);
   - their name for messages (optional).

   Every other setting keeps its default (see the Settings section); the user can change any of
   them later with `hermes -p <agent> house-help set <name> <value>`. If they only use one app,
   pass `--set pronto=false` or `--set snabbit=false` in the next step.
6. **Run setup** with their answers, for example:
   ```bash
   hermes -p <agent> house-help setup --yes --write-soul \
     --set pronto=true --set snabbit=true \
     --set pronto_length=60 --set snabbit_length=60 \
     --set pronto_price_cap=250 --set snabbit_price_cap=250 --set wallet_alert=500
   ```
   Setup prints one line per check. Lines starting with `NEEDS YOU:` are phone steps only the
   user can do (connect the phone, turn on USB debugging, tap Allow, log in to an app). Pass them
   on in plain words, wait until the user says they're done, then run the same setup command
   again. Repeat until it prints `SETUP COMPLETE`. Exit code 0 = complete, 2 = waiting for the
   user, 1 = error (show the user the message).
7. **Reload the agent's instructions:** `hermes -p <agent> sessions refresh-prompts`.
8. **Check:** `hermes -p <agent> house-help doctor` must end with `ALL CHECKS PASSED`.
9. **Show the user where the page is:** `hermes -p <agent> house-help page`.
10. **Tell the user** it's ready, which agent to chat with, and three things to try ("What's open
    tomorrow?", "Book Saturday 3 PM", "Status"). The first slot refresh runs at the next
    scheduled time, or now with `hermes -p <agent> house-help refresh --slots` (a few minutes).

Don't book anything during setup, don't change settings the user didn't choose, and don't change
any other agent.

## Licence

[GNU Affero General Public License v3.0 or later](LICENSE). You may use, change and share it. If
you run a changed version as a service for other people, you must share your changes under the
same licence.

Not affiliated with, endorsed by or connected to Pronto or Snabbit. Automating an app may be
against its terms of use; you are responsible for how you use this plugin. Bookings and payments
it makes are real. It comes with no warranty.