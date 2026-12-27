"""Blink account auth helpers built on top of blinkpy.

Handles interactive login (incl. 2FA) to produce a ``creds.json``, restoring a
session from it, and reading the account's tier and numeric client id — the two
things we need to register our push token.
"""
from __future__ import annotations

import contextlib
import getpass
import json
import os

from aiohttp import ClientSession
from blinkpy.auth import Auth, BlinkTwoFARequiredError
from blinkpy.blinkpy import Blink


async def _json_load(path: str) -> dict:
    with open(path) as fh:
        return json.load(fh)


async def login(username: str, creds_path: str) -> None:
    """Interactive login (password + 2FA) that writes ``creds_path``.

    The password is read from the ``BLINK_PASS`` env var or prompted for; it is
    never stored by this tool beyond what blinkpy persists in ``creds.json``.
    """
    async with ClientSession() as session:
        blink = Blink(session=session)
        pw = os.environ.get("BLINK_PASS") or getpass.getpass("Blink password: ")
        blink.auth = Auth({"username": username, "password": pw}, no_prompt=True, session=session)
        try:
            await blink.start()
        except BlinkTwoFARequiredError:
            code = input("2FA code (check email/SMS): ").strip()
            if not await blink.auth.complete_2fa_login(code):
                raise SystemExit("2FA verification failed")
            blink.setup_urls()
            await blink.get_homescreen()
            await blink.setup_post_verify()
        await blink.save(creds_path)
        os.chmod(creds_path, 0o600)
        print(f"saved credentials -> {creds_path}")
        print(f"devices: {list(blink.cameras)}")


async def restore(session: ClientSession, creds_path: str) -> Blink:
    """Restore a started Blink session from ``creds_path`` (refreshes tokens)."""
    blink = Blink(session=session)
    blink.auth = Auth(await _json_load(creds_path), no_prompt=True, session=session)
    await blink.start()
    with contextlib.suppress(Exception):
        await blink.save(creds_path)  # persist rotated tokens
    return blink


async def account_info(blink: Blink) -> dict:
    """Return the account's tier and numeric client id.

    The REST endpoint ``/clients/{id}/update`` expects the server-assigned
    *numeric* client id (e.g. 1234567), which blinkpy does not expose directly
    but ``/api/v2/users/info`` returns.
    """
    tier = blink.auth.region_id or "prod"
    base = f"https://rest-{tier}.immedia-semi.com"
    async with blink.auth.session.get(f"{base}/api/v2/users/info", headers=blink.auth.header) as resp:
        info = await resp.json()
    return {
        "tier": info.get("tier", tier),
        "client_id": info["client_id"],
        "account_id": info.get("account_id"),
    }
