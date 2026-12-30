# Telegram session encryption

This branch encrypts both Telegram API settings and the exported MTProto session with PBKDF2-SHA256 (310,000 iterations) and AES-256-GCM. It uses mtcute MemoryStorage for all live connections. The encrypted record is stored locally in browser localStorage; the optional remember-tab setting also stores an unencrypted session in sessionStorage. The 30-minute resume limit is checked on access. Leave that option off on shared devices. The prior IndexedDB session database is removed before connecting (close other open Viral Scanner tabs first).

## Maintenance on 30 December 2026

The mobile build uses Vite 6.4.6 and a locked dependency graph. The Windows scanner uses ip-address 10.7.8. The desktop and mobile build directories are separate. A dependency update does not itself rebuild the existing site bundle.

Run **Build and test secure Telegram client** manually from main when needed. It has read access, uses the lockfile and produces an artifact for review. It cannot commit a replacement to the repository. Keep the approved browser bundle and the source revision aligned when publishing a new build.

No secret credentials belong in the repository. A forgotten passphrase cannot be recovered; revoke the browser session in Telegram if necessary. The encrypted local store does not defend against malicious scripts while unlocked. 'Log out and forget' attempts server-side revocation, then deletes local data even without network access; check active sessions in Telegram to confirm revocation when offline.
