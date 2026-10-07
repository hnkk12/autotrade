"""Find your Telegram chat id, save it to .env and send a test alert.

1. Create a bot with @BotFather, put TELEGRAM_BOT_TOKEN=... in .env
2. Open the bot in Telegram and press Start (or send any message)
3. .venv\\Scripts\\python -m tools.telegram_setup
"""
from __future__ import annotations

import re

from bot.config import ROOT, load_config
from bot.notify import Telegram


def save_chat_id(chat_id: str) -> None:
    env = ROOT / ".env"
    text = env.read_text(encoding="utf-8") if env.exists() else ""
    line = f"TELEGRAM_CHAT_ID={chat_id}"
    if re.search(r"^TELEGRAM_CHAT_ID=.*$", text, flags=re.M):
        text = re.sub(r"^TELEGRAM_CHAT_ID=.*$", line, text, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    env.write_text(text, encoding="utf-8")


def main() -> None:
    cfg = load_config()
    token = cfg.secrets.telegram_token
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is empty in .env - create a bot with @BotFather first.")
    tg = Telegram(token, "", enabled=False)
    me = tg.api("getMe")["result"]
    print(f"Bot: @{me['username']}  ->  https://t.me/{me['username']}")
    updates = tg.api("getUpdates", {"timeout": 0})["result"]
    chats = {}
    for u in updates:
        msg = u.get("message") or u.get("my_chat_member") or {}
        chat = msg.get("chat")
        if chat:
            chats[str(chat["id"])] = chat.get("username") or chat.get("title") or chat.get("first_name")
    if not chats:
        raise SystemExit(f"No messages yet. Open https://t.me/{me['username']}, press Start, then run this again.")
    chat_id, who = list(chats.items())[-1]
    print(f"Chat found: {who} (id {chat_id})")
    save_chat_id(chat_id)
    print("Saved TELEGRAM_CHAT_ID to .env")
    tg.chat_id = chat_id
    tg.api("sendMessage", {"chat_id": chat_id, "parse_mode": "HTML",
                           "text": "✅ <b>Kết nối thành công</b>\nBot autotrade sẽ gửi thông báo vào đây."})
    print("Test message sent. Restart the bot (run.bat) to enable alerts.")


if __name__ == "__main__":
    main()
