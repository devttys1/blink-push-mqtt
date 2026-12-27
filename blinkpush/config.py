"""Runtime configuration, loaded from environment variables.

Nothing here contains secrets by default — paths point at files the operator
creates (``creds.json`` from ``blinkpush login``) and MQTT credentials come
from the environment / an env file.
"""
from __future__ import annotations

import os
from dataclasses import dataclass


def _load_env_file(path: str) -> None:
    """Populate os.environ from a simple KEY=VALUE file (does not override)."""
    if not path or not os.path.exists(path):
        return
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            os.environ.setdefault(key.strip(), val.strip())


@dataclass
class Config:
    # Blink account credentials file, created by `blinkpush login`.
    blink_creds: str = "creds.json"
    # FCM device credentials file, created/maintained by the bridge.
    fcm_creds: str = "fcm_creds.json"

    # MQTT broker (your Home Assistant Mosquitto, usually).
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_user: str = ""
    mqtt_pass: str = ""

    # Topic layout.
    discovery_prefix: str = "homeassistant"  # HA MQTT discovery prefix
    base_topic: str = "blink"                # state/command base topic

    # Optional comma-separated device names to pre-create entities for at
    # startup (so automations exist before the first push). Leave empty to
    # create entities lazily on first event per device.
    preseed_devices: str = ""

    # How often (hours) to re-assert our FCM token with Blink.
    reregister_hours: int = 6

    @classmethod
    def from_env(cls, env_file: str | None = None) -> "Config":
        if env_file:
            _load_env_file(env_file)
        return cls(
            blink_creds=os.environ.get("BLINK_CREDS", "creds.json"),
            fcm_creds=os.environ.get("FCM_CREDS", "fcm_creds.json"),
            mqtt_host=os.environ.get("MQTT_HOST", "localhost"),
            mqtt_port=int(os.environ.get("MQTT_PORT", "1883")),
            mqtt_user=os.environ.get("MQTT_USER", ""),
            mqtt_pass=os.environ.get("MQTT_PASS", ""),
            discovery_prefix=os.environ.get("MQTT_DISCOVERY_PREFIX", "homeassistant"),
            base_topic=os.environ.get("MQTT_BASE_TOPIC", "blink"),
            preseed_devices=os.environ.get("BLINK_DEVICES", ""),
            reregister_hours=int(os.environ.get("REREGISTER_HOURS", "6")),
        )
