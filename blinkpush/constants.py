"""Public Blink Android app constants.

None of these are account secrets. They are embedded in the public Blink
Android APK (``com.immediasemi.android.blink``) and are identical for every
user of the app — the Firebase project the app pushes through, and the app's
Play-signing certificate fingerprint. They are what make the app a valid FCM
push target, so a headless receiver must present the same values.

If a future app version rotates these, re-extract them from the APK:
  * Firebase values: ``assets``/``res`` ``google-services``/``values`` or the
    ``FirebaseOptions`` the app logs at startup.
  * Signing-cert SHA-1: parse the APK Signing Block (v2/v3) and SHA-1 the
    first X.509 certificate (see ``tools/apk_cert_sha1.py``).
"""

# --- Firebase project the Blink app receives FCM through ---
FIREBASE_PROJECT_ID = "blink-6c1ea"
FIREBASE_APP_ID = "1:351117235468:android:14fb3ef63df2a7c2"  # android app id
FIREBASE_API_KEY = "AIzaSyBcgwrpglzCZJPUNNeQQnpBbJAFlas_XAI"
MESSAGING_SENDER_ID = "351117235468"

# --- Android app identity used for the native FCM registration ---
ANDROID_PACKAGE = "com.immediasemi.android.blink"
# SHA-1 of the app's Play-signing certificate (hex, lowercase, no colons).
APP_SIGNING_CERT_SHA1 = "65902c52c99a37502bdd4f342db2180c4c73b578"
# App version these were captured against (only used to look plausible to FCM).
APP_VERSION_CODE = "29944474"
APP_VERSION_NAME = "64.0"
# A recent Google Play Services version string (any plausible value works).
GMS_VERSION = "264934029"
# Constant hash of the default Firebase app name ("[DEFAULT]").
FIREBASE_APP_NAME_HASH = "R1dAH9Ui7M-ynoznwBdw01tLxhI"

# Google's legacy GCM/FCM Android registration endpoint.
C2DM_REGISTER_URL = "https://android.apis.google.com/c2dm/register3"

# Blink REST base is per-tier: https://rest-<tier>.immedia-semi.com
def rest_base(tier: str) -> str:
    return f"https://rest-{tier}.immedia-semi.com"
