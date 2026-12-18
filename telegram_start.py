"""
Starts a 3Rhythm program with Telegram connected, without copying any numbers.

    python telegram_start.py                          the alert demo (telegram_demo.py)
    python telegram_start.py echobin_host.py live     the real sorter

It asks for the bot token (shown as stars, never saved), finds the group the bot
is in, sends a test message there, then starts the program with both values set.
"""
import msvcrt
import os
import re
import subprocess
import sys
import time

from echobin_telegram import WorkerNotifier


def read_hidden(prompt):
    """Read one line from the Windows terminal, showing a star for each character."""
    print(prompt, end="", flush=True)
    text = ""
    while True:
        ch = msvcrt.getwch()
        if ch in "\r\n":
            print()
            return text
        if ch == "\x03":                              # Ctrl+C
            raise KeyboardInterrupt
        if ch == "\b":
            if text:
                text = text[:-1]
                print("\b \b", end="", flush=True)
        elif ch in "\x00\xe0":                        # arrow and function keys: two parts
            msvcrt.getwch()
        elif ch.isprintable():
            text += ch
            print("*", end="", flush=True)


def ask_token():
    while True:
        token = read_hidden("Paste the bot token, then press Enter: ").strip()
        if not re.fullmatch(r"\d+:[\w-]{30,}", token):
            print("That is not a bot token. It looks like 123456789:AAH... Try again.")
            continue
        bot = WorkerNotifier(token=token)
        reply = bot._api("getMe", {})
        if reply and reply.get("ok"):
            return bot, reply["result"]["username"]
        print("Telegram did not accept it:", bot._explain(reply) if reply else bot.last_error)


def groups(updates):
    """{chat id: title} of the groups the bot is still in."""
    found = {}
    for upd in updates:
        member = upd.get("my_chat_member")
        msg = upd.get("message") or member or {}
        chat = msg.get("chat") or {}
        if chat.get("type") not in ("group", "supergroup"):
            continue
        found[chat["id"]] = chat.get("title") or "group"
        if member and member["new_chat_member"]["status"] in ("left", "kicked"):
            found.pop(chat["id"])
        if msg.get("migrate_to_chat_id"):            # Telegram upgraded the group: new id
            found[msg["migrate_to_chat_id"]] = found.pop(chat["id"])
    return found


def find_group(bot, username, minutes=10):
    told, end = False, time.time() + minutes * 60
    while time.time() < end:
        reply = bot._api("getUpdates", {"timeout": 0})
        if reply and not reply.get("ok"):
            print("Telegram refused:", bot._explain(reply))
            return None
        found = list(groups((reply or {}).get("result", [])).items())
        if len(found) == 1:
            return found[0]
        if found:
            for i, (_, title) in enumerate(found, 1):
                print(f"  {i}. {title}")
            pick = input("Which group? Type its number: ").strip()
            if pick.isdigit() and 1 <= int(pick) <= len(found):
                return found[int(pick) - 1]
            continue
        if not told:
            print(f"Waiting for the group. On your phone, send this IN THE GROUP: "
                  f"/start@{username}")
            print("If nothing happens, remove the bot from the group and add it again.")
            told = True
        time.sleep(3)
    print("No group found. Check that the bot is in the group, then run this again.")
    return None


def main():
    sys.stdout.reconfigure(errors="replace")         # group names may contain emoji
    bot, username = ask_token()
    print(f"Connected to @{username}")
    group = find_group(bot, username)
    if not group:
        return 1
    chat_id, title = group
    print(f"Group found: {title} ({chat_id})")
    bot.chat_id = str(chat_id)
    if not bot.send_text("✅ 3Rhythm test message. Worker alerts are working."):
        return 1
    program = sys.argv[1:] or ["telegram_demo.py"]
    print("Test message sent. Starting:", " ".join(program), flush=True)
    env = dict(os.environ, ECHOBIN_TELEGRAM_BOT_TOKEN=bot.token,
               ECHOBIN_TELEGRAM_CHAT_ID=bot.chat_id)
    try:
        return subprocess.call([sys.executable, *program], env=env)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
