# blink-push-mqtt

Instant **Blink** doorbell & motion push into **Home Assistant** — headless, with
no phone and no polling. A small Python service registers itself as a native FCM
client on your Blink account, receives the same push notifications your phone
gets, and republishes them to Home Assistant over MQTT (with MQTT discovery).

A doorbell press lands in Home Assistant in ~1–2 seconds as an `event` entity
with `device_class: doorbell`.

> This is an unofficial, community project. It is not affiliated with or endorsed
> by Blink or Amazon. Use it with your own account, at your own risk.

## Why

Blink is cloud-only: live view and events are signalled through Amazon's cloud,
and there is no local push. Existing bridges (e.g. `blinkpy`) can *poll* for
state, but polling is slow and misses the instant a doorbell is pressed. Blink
delivers real-time doorbell/motion events exclusively via push (APNs on iOS, FCM
on Android) to the devices registered on the account. This project becomes one
of those registered devices — headlessly — so you get the event the moment it
happens, without keeping the Blink app installed on a phone.

## How it works

1. **Log in** to Blink with `blinkpy` (handles 2FA) to get an OAuth session.
2. **Mint a native-Android FCM token** for the Blink app's Firebase project. The
   usual `firebase-messaging` library produces a *web-push* token, which Blink
   will not push to — so after bootstrapping the device identity we issue a
   native `c2dm/register3` call presenting the Blink app package and its
   Play-signing certificate fingerprint. That yields a token Blink treats as a
   real Android client.
3. **Register the token** with Blink as our client's `notification_key`
   (`POST /clients/{id}/update`). Blink now fans doorbell/motion pushes to it
   alongside your other devices — it does not displace your phone.
4. **Listen** on FCM and republish each event to MQTT. Native FCM messages are
   plaintext (not web-push encrypted), so we read the payload directly.

See [docs/DESIGN.md](docs/DESIGN.md) for the full write-up.

## Requirements

- Python 3.11+
- An MQTT broker reachable from wherever you run this (typically the Mosquitto
  add-on on your Home Assistant), and the MQTT integration enabled in HA.
- A Blink account.

This runs anywhere with Python + network access to MQTT and the internet — a
NAS, a Raspberry Pi, a small VM, etc. It does not need to run on the Home
Assistant host.

## Install

```bash
git clone https://github.com/OWNER/blink-push-mqtt
cd blink-push-mqtt
python3 -m venv venv && . venv/bin/activate
pip install .
cp config.example.env .env     # then edit .env (MQTT host/user/pass)
```

## Usage

```bash
# 1) Log in once (prompts for password + 2FA code), writes creds.json
blinkpush --env .env login you@example.com

# 2) Register a native FCM token with Blink (also done automatically by `run`)
blinkpush --env .env register

# 3) Run the bridge
blinkpush --env .env run
```

Credentials are stored in `creds.json` (Blink session) and `fcm_creds.json`
(device push identity). Both are gitignored and chmod 600 — keep them private.

### Run as a service (systemd)

```bash
# install into ~/blinkpush with a venv, then:
cp systemd/blinkpush.service ~/.config/systemd/user/
loginctl enable-linger "$USER"
systemctl --user enable --now blinkpush.service
journalctl --user -u blinkpush -f
```

## Home Assistant entities

Published via MQTT discovery under each Blink device (`Blink <name>`):

| Entity        | Type                     | Fires on                         |
|---------------|--------------------------|----------------------------------|
| `Doorbell`    | `event` (doorbell)       | doorbell button press (`ring`)   |
| `Motion`      | `event` (motion)         | a motion alert (`motion`)        |
| `Push event`  | `event` (diagnostic)     | every push, as it arrived        |

With Blink's video descriptions turned on, a motion alert arrives a few seconds
after the motion as a `smart_video_description` push, and its `message` is the
description ("A person is walking up the path"). Without them it is a `motion`
push. `Motion` fires once per clip for either. The description Blink sends
after a doorbell press is not counted as motion.

Each event's payload is attached as attributes: `message`, `created_at`,
`camera`, `network`, `ring_event_id`, and — for motion/clip events — signed
`thumbnail_url` / `animated_video_url`.

Example automation:

```yaml
automation:
  - alias: "Front door pressed"
    trigger:
      - platform: state
        entity_id: event.blink_front_door_doorbell
    action:
      - service: notify.mobile_app
        data:
          message: "Someone is at the front door"
  - alias: "Motion at the front door"
    trigger:
      - platform: state
        entity_id: event.blink_front_door_motion
    action:
      - service: notify.mobile_app
        data:
          message: "{{ trigger.to_state.attributes.message }}"
          data:
            image: "{{ trigger.to_state.attributes.thumbnail_url }}"
```

## Configuration

All configuration is via environment variables (see `config.example.env`):
`MQTT_HOST`, `MQTT_PORT`, `MQTT_USER`, `MQTT_PASS`, `BLINK_CREDS`, `FCM_CREDS`,
`BLINK_DEVICES` (optional pre-seed), `MQTT_DISCOVERY_PREFIX`, `MQTT_BASE_TOPIC`,
`REREGISTER_HOURS`.

## Troubleshooting

- **No events arrive.** Confirm `register` returned success and your account has
  doorbell/motion notifications enabled (Blink app → Settings → Notifications).
  The bridge re-asserts its token every `REREGISTER_HOURS`.
- **`couldn't find in app_data crypto-key`.** You are on an unpatched
  `firebase-messaging`; this project patches it at runtime, so make sure you run
  via `blinkpush` and not a stale script.
- **App version / cert changed.** If a future Blink app version rotates its
  Firebase config or signing cert, update `blinkpush/constants.py` (use
  `tools/apk_cert_sha1.py` for the certificate SHA-1).

## License

MIT — see [LICENSE](LICENSE).
