# Design & reverse-engineering notes

How `blink-push-mqtt` gets instant Blink push events headlessly, and why each
step is necessary. All identifiers below are placeholders.

## Background

Blink runs on Amazon's cloud (the app is a reskinned Ring codebase). There is no
local push: live view is cloud-signalled, and real-time doorbell/motion events
are delivered only as mobile push notifications to the devices registered on the
account — APNs for iOS, **FCM** for Android. `blinkpy` can poll the REST API for
state, but polling can't catch a doorbell press promptly. To get the event the
instant it happens, you have to *be* one of the registered push targets.

## The push model

Each app install registers a **client** with Blink and stores its push token as
that client's `notification_key`:

```
POST https://rest-<tier>.immedia-semi.com/clients/<client_id>/update
Authorization: Bearer <OAuth JWT>
{ "app_version": "...", "os_version": "...",
  "client_name": "...", "notification_key": "<FCM token>" }
```

When a doorbell is pressed, Blink's backend pushes the event to **every**
registered client's token (confirmed: two devices receive the same press
simultaneously). So adding our own client does not steal the push from a phone.

`client_id` here is the **numeric** server id, which `blinkpy` does not expose
directly. It is returned by `GET /api/v2/users/info` as `client_id`.

## Getting a token Blink will actually push to

The obvious approach — register with the common `firebase-messaging` Python
library and set that token as `notification_key` — **does not work**. The
library registers a *web-push* token (its GCM app id looks like
`wp:<package>#<uuid>`). Blink's doorbell push targets native-platform tokens
(it sends Android-package-restricted messages), and FCM will not deliver those
to a web-push registration. The token registers fine (`code: 241`) and the FCM
connection is healthy, but **no data message ever arrives**.

The fix is to obtain a **native-Android** FCM token. Native Android registration
uses Google's legacy endpoint and presents the app's identity:

```
POST https://android.apis.google.com/c2dm/register3
Authorization: AidLogin <androidId>:<securityToken>
app=<package>
cert=<SHA-1 of the app's signing certificate>
device=<androidId>
sender=<messaging_sender_id>
X-subtype=<messaging_sender_id>
X-scope=*
X-appid=<Firebase installation id>
X-Goog-Firebase-Installations-Auth=<FIS auth token>
X-gmp_app_id=<firebase app id>
...  (app version, gms version, etc.)
→ token=<installation-id>:APA91b...
```

The `cert` field — the SHA-1 of the app's Play-signing certificate — is the gate:
Google validates it against the certificate registered for that package in the
Firebase project. The downloaded APK is Play-signed, so its certificate is the
one Firebase expects; extract the SHA-1 by parsing the APK Signing Block (see
`tools/apk_cert_sha1.py`). All the other fields are public app constants or
device-identity values.

We let `firebase-messaging` do the heavy lifting of the device identity (GCM
check-in → `androidId`/`securityToken`, Firebase Installations → `fid` + auth
token), then issue the native `register3` ourselves and keep its token.

### Delivery is keyed by `androidId`, not the token string

FCM routes a message for a token to the `androidId` the token is registered
under, and delivers it over that device's MCS (mtalk) connection. So the same
`androidId` must be used both for the native `register3` and for the MCS
listener — then any token registered under it is received.

## Receiving: the native-message gotcha

`firebase-messaging` assumes **web-push** and tries to decrypt every incoming
data message using `crypto-key` / `encryption` headers found in the message's
`app_data`. A **native** FCM message has neither — its payload is plaintext
key/value pairs in `app_data`. The unpatched library therefore raises:

```
RuntimeError: couldn't find in app_data crypto-key
```

…and drops the (successfully delivered!) message. The fix is a one-method patch:
if there is no `crypto-key`, treat `app_data` as the payload and hand it to the
callback directly. This project applies that patch at import time
(`blinkpush/listener.py`).

## Event payloads

A doorbell press arrives as plaintext `app_data`:

```json
{
  "event_type": "button_press",
  "target": "doorbell",
  "target_name": "<device name>",
  "target_id": "<doorbell id>",
  "camera": "<doorbell id>",
  "network": "<network id>",
  "account_id": "<account id>",
  "ring_event_id": "<event id>",
  "created_at": "<ISO-8601 UTC>",
  "message": "🔔 Someone is at your <device name>",
  "estimated_clip_length": "10",
  "category": "media",
  "tier": "<tier>"
}
```

A motion alert is a `motion` push, or, on accounts with video descriptions
turned on, only a `smart_video_description` push a few seconds later whose
`message` is the description. Both carry the same keys as a press (including
`ring_event_id`), plus signed `thumbnail_url` and `animated_video_url` links to
the captured still and clip, which open without a login while they last.

A doorbell press is followed about 30 seconds later by a
`smart_video_description` for the press clip. It has the same `created_at` as
the press and its message starts with a bell emoji; the bridge uses both to
keep it from counting as motion.

## Mapping to Home Assistant

Each device becomes an HA device (`identifiers: ["blink_<slug(name)>"]`) with:

- a `Doorbell` **event** entity (`device_class: doorbell`, `event_types:
  ["ring"]`, the type Home Assistant requires of a doorbell event entity) that
  fires on `button_press`;
- a `Motion` **event** entity (`device_class: motion`, `event_types:
  ["motion"]`) that fires once per motion clip;
- a diagnostic `Push event` entity that fires on every push.

Payload fields are attached as event attributes. Entities are published with
MQTT discovery (retained) so they appear automatically and survive restarts.

## Keeping it alive

The OAuth bearer rotates and clients are expected to re-assert their
`notification_key` periodically (the app does so on every launch). The bridge
re-registers on startup and every `REREGISTER_HOURS`.

FCM redelivers pushes it has not seen acknowledged when the listener
reconnects, so a restart can replay the last event. The bridge drops any push
whose `created_at` is more than two minutes old and de-duplicates on
`ring_event_id`, so a reconnect never produces a phantom ring.

## Limitations & notes

- Relies on public, app-embedded constants (Firebase project, signing-cert
  SHA-1). If a future app version rotates them, update `blinkpush/constants.py`.
- This is cloud-signalled, not local: the event still originates from Blink's
  backend. It removes the need for a phone and for polling, not the cloud.
- Respect Blink's terms of service and use only with your own account.
