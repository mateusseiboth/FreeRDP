# FreeRDP server pieces for Android (Soong)

`Android.bp` at the top of this tree builds, for the platform, what an Android RDP server needs
from FreeRDP: WinPR, libfreerdp (codecs and SIMD primitives included), the server channels
(gfx, display control, clipboard, sound, multiparty, remote assistance, dynamic channels),
server common and the shadow server library without a platform subsystem. The platform side
(screen capture, input injection, clipboard, audio) and the `ShadowSubsystemEntry` /
`ShadowSubsystemName` symbols the shadow library expects come from the app that links these
libraries (`packages/apps/PcRemote` in LineageOS for PCs).

TLS and crypto use the platform's BoringSSL (`libcrypto`, `libssl`); H.264 encoding uses
MediaCodec through `libmediandk` (FreeRDP's MediaCodec backend), with RemoteFX progressive,
RemoteFX and planar as fallbacks.

## Regenerating

The source lists, defines and per file SIMD flags come from a CMake configuration done with the
NDK, so they always match FreeRDP's own build:

```sh
export ANDROID_NDK_HOME=~/Android/Sdk/ndk/27.1.12297006
android/configure-server.sh /tmp/frdp-x86_64
android/configure-server.sh /tmp/frdp-arm64 -DANDROID_ABI=arm64-v8a
android/gen-android-bp.py /tmp/frdp-x86_64 /tmp/frdp-arm64
```

`gen-android-bp.py` rewrites `Android.bp` and the generated headers in `android/gen/`
(version, build flags, configuration). Run it again after changing FreeRDP's sources or the
options in `configure-server.sh`.
