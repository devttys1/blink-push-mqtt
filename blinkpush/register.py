"""FCM registration.

Two steps:

1. ``ensure_native_fcm_token`` — get a *native-Android* FCM token for the Blink
   Firebase app. The ``firebase-messaging`` library registers a web-push style
   token, which Blink's backend will NOT push doorbell events to (it targets
   native-platform tokens). So we let the library bootstrap the device identity
   (GCM check-in + Firebase installation), then issue a native ``c2dm/register3``
   call ourselves — with the app package and its signing-cert SHA-1 — to obtain
   a token Blink treats as a real Android client.

2. ``register_token_with_blink`` — tell Blink to push to that token by setting
   it as our client's ``notification_key`` via ``POST /clients/{id}/update``.
"""
from __future__ import annotations

import json
import logging
import os

import aiohttp
from aiohttp import ClientSession
from firebase_messaging import FcmPushClient, FcmRegisterConfig
from firebase_messaging.fcmregister import FcmRegister

from . import constants as C
from .blink_auth import account_info, restore

log = logging.getLogger("blinkpush.register")


def fcm_config() -> FcmRegisterConfig:
    return FcmRegisterConfig(
        project_id=C.FIREBASE_PROJECT_ID,
        app_id=C.FIREBASE_APP_ID,
        api_key=C.FIREBASE_API_KEY,
        messaging_sender_id=C.MESSAGING_SENDER_ID,
        bundle_id=C.ANDROID_PACKAGE,
    )


def _save_creds(path: str, creds: dict) -> None:
    with open(path, "w") as fh:
        json.dump(creds, fh)
    os.chmod(path, 0o600)


async def ensure_native_fcm_token(fcm_creds_path: str) -> str:
    """Return a native-Android FCM token, (re)registering if needed.

    Bootstraps device identity via firebase-messaging (check-in + installation),
    then performs a native ``register3`` so Blink will deliver to it. The token
    is stored in ``fcm_creds_path`` under ``fcm.registration.token``.
    """
    cfg = fcm_config()
    creds = json.load(open(fcm_creds_path)) if os.path.exists(fcm_creds_path) else None

    # 1) ensure GCM check-in + Firebase installation exist (webpush bootstrap).
    def _on_update(c):
        _save_creds(fcm_creds_path, c)

    async with ClientSession() as session:
        client = FcmPushClient(lambda *a: None, cfg, creds, _on_update,
                               http_client_session=session)
        await client.checkin_or_register()
    creds = json.load(open(fcm_creds_path))

    android_id = creds["gcm"]["android_id"]
    security_token = creds["gcm"]["security_token"]
    fid = creds["fcm"]["installation"]["fid"]
    fis_auth = creds["fcm"]["installation"]["token"]

    # 2) native register3 — app + signing cert make this a real Android client.
    headers = {
        "Authorization": f"AidLogin {android_id}:{security_token}",
        "app": C.ANDROID_PACKAGE,
        "gcm_ver": C.GMS_VERSION,
        "User-Agent": f"com.google.android.gms/{C.GMS_VERSION} (Linux; U; Android 13)",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    body = {
        "X-subtype": C.MESSAGING_SENDER_ID,
        "sender": C.MESSAGING_SENDER_ID,
        "X-app_ver": C.APP_VERSION_CODE,
        "X-osv": "33",
        "X-cliv": "fcm-26.0.2",
        "X-gmsv": C.GMS_VERSION,
        "X-appid": fid,
        "X-scope": "*",
        "X-Goog-Firebase-Installations-Auth": fis_auth,
        "X-gmp_app_id": C.FIREBASE_APP_ID,
        "X-firebase-app-name-hash": C.FIREBASE_APP_NAME_HASH,
        "X-app_ver_name": C.APP_VERSION_NAME,
        "app": C.ANDROID_PACKAGE,
        "device": android_id,
        "app_ver": C.APP_VERSION_CODE,
        "gcm_ver": C.GMS_VERSION,
        "plat": "0",
        "cert": C.APP_SIGNING_CERT_SHA1,
        "target_ver": "36",
    }
    async with ClientSession() as session:
        async with session.post(C.C2DM_REGISTER_URL, headers=headers, data=body) as resp:
            text = await resp.text()
    if not text.startswith("token="):
        raise RuntimeError(f"native register3 failed: {text!r}")
    token = text.split("=", 1)[1].strip()
    creds.setdefault("fcm", {}).setdefault("registration", {})["token"] = token
    creds.setdefault("gcm", {})["app_id"] = f"android:{C.ANDROID_PACKAGE}"
    _save_creds(fcm_creds_path, creds)
    log.info("native FCM token registered (androidId=%s)", android_id)
    return token


async def register_token_with_blink(blink_creds_path: str, fcm_token: str,
                                    client_name: str = "blink-push-mqtt") -> None:
    """Set ``fcm_token`` as our Blink client's push ``notification_key``."""
    async with ClientSession() as session:
        blink = await restore(session, blink_creds_path)
        info = await account_info(blink)
        base = C.rest_base(info["tier"])
        headers = dict(blink.auth.header)
        headers["app-build"] = f"ANDROID_{C.APP_VERSION_CODE}"
        headers["user-agent"] = f"Blink/{C.APP_VERSION_NAME} (Android)"
        headers["Content-Type"] = "application/json; charset=UTF8"
        payload = {
            "app_version": f"{C.APP_VERSION_NAME} ({C.APP_VERSION_CODE})",
            "os_version": "13",
            "client_name": client_name,
            "notification_key": fcm_token,
        }
        url = f"{base}/clients/{info['client_id']}/update"
        async with session.post(url, headers=headers, json=payload) as resp:
            text = await resp.text()
            if resp.status != 200:
                raise RuntimeError(f"Blink register failed {resp.status}: {text}")
            log.info("registered notification_key with Blink (client=%s)", info["client_id"])
