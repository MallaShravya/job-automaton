#!/usr/bin/env python3
"""List all Telegram channels the user is subscribed to."""

import asyncio
from telethon import TelegramClient
from telethon.tl.types import Channel

API_ID = 37075976
API_HASH = "5e25e686cf3e95717e7b7e0d1bdb6c6b"
SESSION_FILE = "job_automaton_session"

async def main():
    client = TelegramClient(SESSION_FILE, API_ID, API_HASH)
    await client.start()

    print("Fetching your channels...\n")
    dialogs = await client.get_dialogs()

    channels = []
    for d in dialogs:
        if isinstance(d.entity, Channel) and d.entity.broadcast:
            channels.append({
                "id": d.entity.id,
                "title": d.entity.title,
                "username": d.entity.username or "(private)",
            })

    print(f"Found {len(channels)} channels:\n")
    for i, ch in enumerate(channels, 1):
        username = f"@{ch['username']}" if ch['username'] != "(private)" else "(private)"
        print(f"  {i:3}. {ch['title']:<40} {username:<25} ID: {ch['id']}")

    await client.disconnect()

if __name__ == "__main__":
    asyncio.run(main())
