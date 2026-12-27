"""MQTT publishing + Home Assistant discovery for Blink push events.

Each Blink device becomes an HA device with:
  * a ``Doorbell`` event entity (device_class ``doorbell``) that fires ``press``;
  * a diagnostic ``Push event`` entity carrying every push (motion, clips, ...).

Device identifiers follow ``blink_<slug(name)>`` so entities merge with any
other Blink bridge publishing under the same scheme.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

import paho.mqtt.client as mqtt

from .config import Config

log = logging.getLogger("blinkpush.mqtt")

# event_type values we surface as distinct HA event types; others -> "other".
KNOWN_EVENTS = ["button_press", "motion", "smart_video_description", "clip"]
# payload keys copied onto the HA event as attributes.
ATTR_KEYS = (
    "message", "created_at", "target_id", "camera", "network", "account_id",
    "ring_device_id", "ring_event_id", "estimated_clip_length",
    "thumbnail_url", "animated_video_url",
)


# FCM redelivers unacknowledged pushes when the listener reconnects; anything
# older than this is dropped so a restart never causes a phantom ring.
MAX_EVENT_AGE_S = 120


def event_age(created_at: str | None) -> float | None:
    """Seconds since ``created_at`` (ISO 8601), or None if absent/unparseable."""
    if not created_at:
        return None
    try:
        ts = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - ts).total_seconds()


def slug(s: str) -> str:
    return "".join(c.lower() if c.isalnum() else "_" for c in s).strip("_")


class MqttBridge:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.avail = f"{cfg.base_topic}/push_status"
        self._seen: set[str] = set()
        self._recent: list[tuple] = []  # dedupe keys of recently published events
        self.client = mqtt.Client(client_id="blink-push-mqtt",
                                  callback_api_version=mqtt.CallbackAPIVersion.VERSION2)
        if cfg.mqtt_user:
            self.client.username_pw_set(cfg.mqtt_user, cfg.mqtt_pass)
        self.client.will_set(self.avail, "offline", retain=True)

    def connect(self) -> None:
        self.client.connect(self.cfg.mqtt_host, self.cfg.mqtt_port, 30)
        self.client.loop_start()
        self.client.publish(self.avail, "online", retain=True)
        log.info("mqtt connected to %s:%s", self.cfg.mqtt_host, self.cfg.mqtt_port)

    def _device(self, name: str) -> dict:
        return {
            "identifiers": [f"blink_{slug(name)}"],
            "name": f"Blink {name}",
            "manufacturer": "Blink",
        }

    def ensure_discovery(self, name: str) -> None:
        ds = slug(name)
        if ds in self._seen:
            return
        dev = self._device(name)
        disc = self.cfg.discovery_prefix
        base = self.cfg.base_topic
        self.client.publish(
            f"{disc}/event/blink_{ds}/doorbell/config",
            json.dumps({
                "name": "Doorbell", "device_class": "doorbell",
                "state_topic": f"{base}/{ds}/doorbell", "event_types": ["press"],
                "availability_topic": self.avail,
                "unique_id": f"blink_{ds}_doorbell_evt", "device": dev,
            }), retain=True)
        self.client.publish(
            f"{disc}/event/blink_{ds}/push_event/config",
            json.dumps({
                "name": "Push event", "device_class": None,
                "state_topic": f"{base}/{ds}/push_event",
                "event_types": KNOWN_EVENTS + ["other"],
                "availability_topic": self.avail,
                "unique_id": f"blink_{ds}_push_evt",
                "entity_category": "diagnostic", "device": dev,
            }), retain=True)
        self._seen.add(ds)
        log.info("published HA discovery for device %r", name)

    def publish_event(self, data: dict) -> None:
        et = data.get("event_type", "")
        name = data.get("camera_name") or data.get("target_name") or "Blink"
        ds = slug(name)
        age = event_age(data.get("created_at"))
        if age is not None and age > MAX_EVENT_AGE_S:
            log.info("dropped stale %s for %s (%.0fs old)", et or "push", name, age)
            return
        key = (et, name, data.get("ring_event_id"), data.get("created_at"))
        if key[2:] != (None, None):
            if key in self._recent:
                log.info("dropped duplicate %s for %s", et or "push", name)
                return
            self._recent = (self._recent + [key])[-50:]
        self.ensure_discovery(name)
        attrs = {k: data[k] for k in ATTR_KEYS if data.get(k)}
        norm = et if et in KNOWN_EVENTS else "other"
        base = self.cfg.base_topic
        self.client.publish(f"{base}/{ds}/push_event", json.dumps({"event_type": norm, **attrs}))
        if et == "button_press":
            self.client.publish(f"{base}/{ds}/doorbell", json.dumps({"event_type": "press", **attrs}))
            log.info("DOORBELL press -> %s", name)
        else:
            log.info("push %s -> %s", norm, name)
