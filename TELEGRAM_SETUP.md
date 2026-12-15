# 3Rhythm Telegram bot: setup for teammates

The bot sends a message to a Telegram group when a bin is full, reminds the workers until it is emptied, and says thank you when it is. Anyone in the group can type `/status` to see how full every bin is.

You do **not** need the hardware to try it.

## What you need

- Python 3.12 (the same one used for the rest of the project)
- A Telegram account
- These files from the repo, all in the **same folder**: `echobin_telegram.py`, `telegram_demo.py`, `echobin_host.py`
- Nothing to install: the bot uses only Python's built-in libraries

## Rules (please read)

- **Never** put the bot token in the code, in GitHub, or in a group chat. Anyone with the token controls the bot.
- If the token leaks, send `/revoke` to @BotFather. It gives a new token and stops the old one.
- Only **one laptop at a time** should run the bot with the same token, otherwise `/status` replies late or not at all. The easiest fix is to make **your own bot** (step 1) and add it to the shared group.

## Step 1: make your own bot

1. In Telegram, search for **@BotFather** and open the chat.
2. Send `/newbot`.
3. It asks for a name. Type `3Rhythm Alerts`.
4. It asks for a username. It must be unique and end in `bot`, for example `ThreeRhythmAlertsBot`. If it is taken, add something, like `ThreeRhythm_YourName_bot`.
5. BotFather replies with a **token** like `123456789:AAH...`. Copy it. Keep it private.

## Step 2: add the bot to the group

1. Open the shared 3Rhythm group in Telegram (or make a new group with your teammates).
2. Open the group's settings, choose **Add member**, search for your bot's username and add it.
3. Send any message in the group, for example `hello`.

## Step 3: open a terminal in the 3Rhythm folder

1. Open the 3Rhythm folder in File Explorer.
2. Click the address bar at the top, type `cmd` and press Enter.
3. A black window opens, already in that folder. Use this window for every command below.

## Step 4: set the token and find the group

Type each line and press Enter. Use your own token. No quotes, no spaces around `=`.

```
set ECHOBIN_TELEGRAM_BOT_TOKEN=123456789:AAH-your-real-token
python echobin_telegram.py find-chat
```

It prints a line like:

```
-1001234567890    3Rhythm team
```

That number is the group's **chat ID**. Set it, then send a test message:

```
set ECHOBIN_TELEGRAM_CHAT_ID=-1001234567890
python echobin_telegram.py test
```

A message "3Rhythm test message. Worker alerts are working." should appear in the group.

## Step 5: try the full demo (about 2 minutes)

```
python telegram_demo.py
```

It pretends the glass bin fills up. The group receives:

1. 🔴 a full alert when the bin passes 80%
2. ⏰ a reminder every 30 seconds while nobody empties it
3. ✅ an "emptied" message

While it runs:

- Press **✅ I'm on it** under a full alert or reminder. The group sees "👷 your name is emptying the GLASS bin", the button disappears and reminders for that bin pause for 60 minutes. The final message then says who emptied it.
- Type `/status` in the group. The bot replies with the bin levels.

## Later: with the real hardware

```
python echobin_host.py live
```

The same alerts now come from the real sensors. Optional settings, set before running:

```
set ECHOBIN_LOCATION=Block A, ground floor bin room
set ECHOBIN_REMIND_MINUTES=30
```

The bot also writes every message it sends to `telegram_alerts.csv` (time, kind, bin, percent, delivered, by).

## Alerts from the 3Rhythm Simulator

The simulator sends the same alerts when you move a bin's fullness slider. Every level goes through the same bot as the real sensors: one alert when a bin reaches 80%, a reminder every 30 minutes while it stays full, and an "emptied" message when it drops to 30% or less (after that the bin can alert again).

**On your laptop:** set the two values from step 4, then start the simulator. Telegram turns on by itself when both are set; the terminal prints `Telegram alerts: ON`.

```
set ECHOBIN_TELEGRAM_BOT_TOKEN=123456789:AAH-your-real-token
set ECHOBIN_TELEGRAM_CHAT_ID=-1001234567890
python sim_demo/sim_server.py
```

**Online (Render):** open the simulator service on render.com, go to **Environment**, add `ECHOBIN_TELEGRAM_BOT_TOKEN` and `ECHOBIN_TELEGRAM_CHAT_ID` with your values, and save. Render restarts the simulator with alerts on. The values stay in Render's settings, never in GitHub. To turn alerts off again, delete them or add `ECHOBIN_TELEGRAM=0`.

Good to know:

- Only one program may run the bot at a time. Stop `telegram_demo.py` or `echobin_host.py live` on your laptop while the online simulator uses the same bot, otherwise `/status` and the "I'm on it" button stop answering (alerts are still sent). The simulator's log says `another program is already polling this bot` when this happens.
- The free Render plan sleeps after about 15 minutes without visitors. A sleeping simulator sends nothing, including reminders; moving a slider or opening the dashboard wakes it. Render's disk is wiped on restart, so the simulator starts with no open alerts and a bin that is still full alerts once more. (On a laptop the alerts are kept in `sim_demo/SIMULATED_DATA/echobin.db`.)
- Streamlit Community Cloud has no background worker, so the website dashboard never sends Telegram itself. The bot always runs in the program that receives the readings: the simulator, or `echobin_host.py live`.
- The online simulator is public: anyone with its link can move a slider and make the bot post in your group. Use a test group for demos.
- Check it any time with `python sim_demo/test_telegram_alerts.py`. It runs the simulator against a fake Telegram, so nothing is posted.

## How an alert moves (since December 2026)

Each full bin is one alert with an id, stored in `echobin.db`: **New** (message sent) → **Acknowledged** (an admin pressed Acknowledge on the dashboard) → **Emptying in progress** (a worker pressed "I'm on it", or an admin assigned it) → **Resolved** (the sensor reads 30% or less, or an admin pressed Mark emptied). Reminders pause for 60 minutes after Acknowledge or "I'm on it". A bin marked emptied by hand can alert again only after its sensor reads 30% or less, so it never spams the group.

Every message is stored with its real result: Sent (with Telegram's message id), Failed (with Telegram's reason), Not sent: Telegram off, or Not sent: too late. The dashboard's **Alerts** page shows all of it. `/report` in the group (or `python echobin_telegram.py report`) sends today's summary; set `ECHOBIN_DAILY_REPORT_HOUR=20` for one every evening.

## Alerts page on the dashboard

Start the dashboard as usual, sign in, then open **Alerts** in the sidebar: open alerts with their buttons, the alert history with response and emptying times, and the message delivery log. Run the dashboard from the same folder as `echobin_host.py live` (or set `ECHOBIN_DATA_DIR` to that folder), because both use the same `echobin.db`.

## Something went wrong?

| What you see | What to do |
|---|---|
| `can't open file ... echobin_telegram.py` | The file is not in this folder. Copy it into the folder the terminal is in. |
| `Telegram refused or could not be reached` | The token is mistyped or Telegram is blocked. Copy the token again from BotFather. Test it in a browser: `https://api.telegram.org/bot<token>/getMe` should show `"ok":true`. Try your phone's hotspot. |
| `No chats yet` | Add the bot to the group, send a message in the group, run `find-chat` again. |
| No message arrives after `test` | The chat ID is wrong, or the bot is not in the group. Run `find-chat` again. |
| `/status` does not answer | The bot only answers while `telegram_demo.py` or `echobin_host.py live` is running, and only in the group set as the chat ID. |
| Settings gone after reopening the terminal | The `set` lines only last until the window closes. Run them again in the new window. |
