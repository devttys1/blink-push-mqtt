"""blinkpush CLI: login, register, run."""
from __future__ import annotations

import argparse
import asyncio
import logging

from .blink_auth import login
from .config import Config
from .listener import run as run_listener
from .register import ensure_native_fcm_token, register_token_with_blink


def _cfg(args) -> Config:
    cfg = Config.from_env(env_file=args.env)
    if args.creds:
        cfg.blink_creds = args.creds
    return cfg


async def cmd_login(args) -> None:
    await login(args.username, _cfg(args).blink_creds)


async def cmd_register(args) -> None:
    cfg = _cfg(args)
    token = await ensure_native_fcm_token(cfg.fcm_creds)
    await register_token_with_blink(cfg.blink_creds, token)
    print("registered; FCM token stored in", cfg.fcm_creds)


async def cmd_run(args) -> None:
    cfg = _cfg(args)
    # Make sure a token exists and Blink knows it before we start listening.
    token = await ensure_native_fcm_token(cfg.fcm_creds)
    await register_token_with_blink(cfg.blink_creds, token)
    await run_listener(cfg)


def main() -> None:
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    # blinkpy logs the account's network/camera layout at INFO; keep it out of the journal.
    logging.getLogger("blinkpy").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser(prog="blinkpush",
                                description="Headless Blink push -> Home Assistant via MQTT")
    ap.add_argument("--env", help="path to an env file (KEY=VALUE) to load")
    ap.add_argument("--creds", default=None,
                    help="Blink credentials file (overrides BLINK_CREDS; login writes this)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("login", help="log in to Blink (handles 2FA) and save creds")
    p.add_argument("username", help="Blink account email")
    p.set_defaults(func=cmd_login)

    p = sub.add_parser("register", help="register a native FCM token with Blink")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("run", help="register (if needed) and run the push bridge")
    p.set_defaults(func=cmd_run)

    args = ap.parse_args()
    asyncio.run(args.func(args))


if __name__ == "__main__":
    main()
