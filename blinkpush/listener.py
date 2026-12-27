"""FCM listener: receive Blink push events and bridge them to MQTT.

Includes the key fix for native Blink pushes: ``firebase-messaging`` assumes
web-push encryption and raises ``couldn't find in app_data crypto-key`` on a
native FCM message (whose payload is plaintext key/value pairs). We patch
``_handle_data_message`` to pass native messages straight through.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os

from aiohttp import ClientSession
from firebase_messaging import FcmPushClient, FcmPushClientConfig
from firebase_messaging.fcmpushclient import FcmPushClient as _FPC

from .config import Config
from .mqtt_bridge import MqttBridge, slug
from .register import fcm_config, register_token_with_blink

log = logging.getLogger("blinkpush.listener")

# --- patch firebase-messaging to handle native (non-webpush) messages ---
_orig_handle = _FPC._handle_data_message


def _handle_native(self, msg):
    data = {ad.key: ad.value for ad in msg.app_data}
    if "crypto-key" not in data:  # native message: plaintext app_data
        try:
            self.callback(data, msg.persistent_id, self.callback_context)
        except Exception as exc:  # noqa: BLE001
            log.exception("callback error: %s", exc)
        return
    return _orig_handle(self, msg)  # webpush message: original path


_FPC._handle_data_message = _handle_native


async def _reregister_loop(cfg: Config) -> None:
    """Periodically re-assert our FCM token with Blink (bearer rotates)."""
    while True:
        # `run` registers once at startup, so wait a full interval first.
        await asyncio.sleep(max(1, cfg.reregister_hours) * 3600)
        try:
            token = json.load(open(cfg.fcm_creds))["fcm"]["registration"]["token"]
            await register_token_with_blink(cfg.blink_creds, token)
        except Exception as exc:  # noqa: BLE001
            log.warning("re-register failed: %s", exc)


async def run(cfg: Config) -> None:
    bridge = MqttBridge(cfg)
    bridge.connect()
    for name in [n.strip() for n in cfg.preseed_devices.split(",") if n.strip()]:
        bridge.ensure_discovery(name)

    creds = json.load(open(cfg.fcm_creds))

    def on_update(c):
        with open(cfg.fcm_creds, "w") as fh:
            json.dump(c, fh)
        os.chmod(cfg.fcm_creds, 0o600)

    def on_notification(data, persistent_id, ctx):
        bridge.publish_event(data)

    async with ClientSession() as session:
        client = FcmPushClient(on_notification, fcm_config(), creds, on_update,
                               config=FcmPushClientConfig(), http_client_session=session)
        await client.checkin_or_register()
        await client.start()
        asyncio.create_task(_reregister_loop(cfg))
        log.info("blinkpush listening (androidId=%s)", creds["gcm"]["android_id"])
        while True:
            await asyncio.sleep(5)
