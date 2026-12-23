#!/usr/bin/env python3
#
# SPDX-FileCopyrightText: Evolution X
# SPDX-License-Identifier: Apache-2.0
#
"""Writes the display names of everyone with a donor role on Discord to donors.json,
grouped by role.

Environment:
  DISCORD_BOT_TOKEN  bot token; the app needs the Server Members intent
  DISCORD_GUILD_ID   server ID
  DONOR_ROLES        donor role names or IDs, comma separated, highest tier first
  HIDDEN_ROLES       optional; members with any of these roles are left out
"""

import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

API = "https://discord.com/api/v10"
OUTPUT = Path(__file__).resolve().parent / "donors.json"
PAGE_SIZE = 1000
MAX_NAME_LENGTH = 32
# Invisible characters that can reorder or blank out the surrounding text
STRIP = set("\u200b\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069\ufeff")

# "name [device]" or "name (device)"
TAG_SUFFIX = re.compile(r"\s*(?:\[[^\]]*\]?|\([^)]*\)?)\s*$")
# "name-Xiaomi 9T pro", "name Pixel9a/POCO F7"; needs a model number after the brand
DEVICE_SUFFIX = re.compile(
    r"[\s\-\u2013\u2014/,]+(?:Google|Pixel|Xiaomi|Redmi|POCO|Mi|OnePlus|Samsung|Galaxy|Moto|"
    r"Motorola|Realme|Nothing|Nokia|Sony|Xperia|Asus|Zenfone|Oppo|Vivo|iQOO|Lenovo|Infinix)"
    r"(?:\s+[a-z]*\s*|(?=\d))[a-z]{0,2}\d.*$", re.IGNORECASE)


def env_list(name):
    return [i.strip() for i in os.environ.get(name, "").split(",") if i.strip()]


def get(path, token):
    request = urllib.request.Request(API + path, headers={
        "Authorization": f"Bot {token}",
        "User-Agent": "DiscordBot (https://github.com/Evolution-X/www_gitres, 1.0)",
    })
    for _ in range(5):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                sys.exit(f"Discord API returned HTTP {e.code}: {e.read().decode(errors='replace')}")
            time.sleep(float(e.headers.get("Retry-After", 5)) + 0.5)
    sys.exit("Still rate limited by Discord, giving up")


def resolve_roles(wanted, role_names):
    """Turns role names or IDs into IDs, keeping the order."""
    ids = []
    for role in wanted:
        matches = [role] if role in role_names else \
            [i for i, name in role_names.items() if name.strip() == role]
        if len(matches) != 1:
            sys.exit(f"{len(matches)} roles match '{role}'. Rename it here or use its ID")
        ids += matches
    return ids


def fetch_members(guild, token):
    after = "0"
    while True:
        page = get(f"/guilds/{guild}/members?limit={PAGE_SIZE}&after={after}", token)
        yield from page
        if len(page) < PAGE_SIZE:
            return
        after = max((m["user"]["id"] for m in page), key=int)


def display_name(member):
    user = member["user"]
    for name in (member.get("nick"), user.get("global_name"), user.get("username")):
        clean = "".join(c for c in name or ""
                        if c not in STRIP and unicodedata.category(c) != "Cc")
        # Nicknames here often carry a device, mostly as "name | device"; keep the name only
        clean = re.split(r"[|\uff5c]", clean)[0].strip() or clean
        for suffix in (TAG_SUFFIX, DEVICE_SUFFIX):
            clean = suffix.sub("", clean).strip() or clean
        clean = " ".join(clean.split())[:MAX_NAME_LENGTH]
        if clean:
            return clean
    return None


def donors_by_role(members, donor_roles, hidden_roles):
    """Maps each donor role to its names; members count for their highest tier only."""
    names = {role: set() for role in donor_roles}
    for member in members:
        roles = set(member.get("roles", []))
        tier = next((r for r in donor_roles if r in roles), None)
        if member["user"].get("bot") or tier is None or roles & hidden_roles:
            continue
        name = display_name(member)
        if name:
            names[tier].add(name)
    return {r: sorted(n, key=lambda s: (s.casefold(), s)) for r, n in names.items()}


def main():
    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    guild = os.environ.get("DISCORD_GUILD_ID", "").strip()
    wanted = env_list("DONOR_ROLES")
    if not (token and guild and wanted):
        sys.exit("DISCORD_BOT_TOKEN, DISCORD_GUILD_ID and DONOR_ROLES must be set")

    role_names = {r["id"]: r["name"] for r in get(f"/guilds/{guild}/roles", token)}
    donor_roles = resolve_roles(wanted, role_names)
    hidden_roles = set(resolve_roles(env_list("HIDDEN_ROLES"), role_names))

    donors = donors_by_role(fetch_members(guild, token), donor_roles, hidden_roles)
    tiers = [{"name": role_names[r], "donors": n} for r, n in donors.items() if n]
    if not tiers:
        # Most likely something is misconfigured; keep the published list
        sys.exit("No donors found, leaving donors.json alone")

    OUTPUT.write_text(json.dumps({"tiers": tiers}, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    for tier in tiers:
        print(f"{tier['name']}: {len(tier['donors'])}")


if __name__ == "__main__":
    main()
