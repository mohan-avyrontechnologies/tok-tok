# Recording a cellular call

Tok-Tok can record the call the phone is actually on — both the far end and
the near end, taken from the telephony stream rather than from a microphone
pointed at a speaker. The code for it is built and shipped.

It will not work on your phone, and this document is mostly about why, and
about the exact conditions under which it does.

## What decides it

One permission: `android.permission.CAPTURE_AUDIO_OUTPUT`. It is what
`MediaRecorder.AudioSource.VOICE_CALL` requires, and Android declares it

```
protectionLevel="signature|privileged"
```

which means it is granted only to an application signed with the platform key
or installed into the system image as a *privileged* app. There is no runtime
prompt for it. There is no developer option, no ADB grant (`pm grant` works
only on runtime "dangerous" permissions), and no role that confers it.

**Being the default dialer does not help.** This is the most common wrong
guess, and it costs weeks. Google's own documentation for the dialer role
says it "must not have any calling capability, and must consist solely of the
user interface for calling." The role grants call *control* and call *UI*.
BCR, the reference open-source call recorder, needs `CAPTURE_AUDIO_OUTPUT`
*and* `CONTROL_INCALL_EXPERIENCE` — and states plainly that stock unrooted
firmware is unsupported.

Routes that are closed, all verified rather than assumed:

| Route | Why not |
|---|---|
| `AudioSource.VOICE_CALL` on a normal install | Needs the permission above |
| `InCallService` / `ROLE_DIALER` | UI only, by documentation |
| `ConnectionService` (incl. self-managed) | Reports *your app's* calls to Telecom. Cannot attach to a carrier call |
| `MediaProjection` audio capture | Captures `USAGE_UNKNOWN`/`GAME`/`MEDIA` only. Telephony is `USAGE_VOICE_COMMUNICATION` |
| `RECORD_AUDIO` during a call | "The call always receives audio. An ordinary app can only capture if it is an accessibility service or a privileged app." The app gets **silence, not an error** |
| Accessibility service | Banned by Play policy since 11 May 2022 for this use |
| Samsung Knox | `CALL_SCREEN_INCALL_RECORD` only *disables* the control; the policy is US-models-only |
| Android Enterprise / Device Owner | A DPC cannot grant itself a `signature\|privileged` permission |

Android version is not a factor. 10 through 16 are equally closed; this is not
fragmentation to be worked around.

## What is already built

- `apps/mobile/modules/call-capture` — a local Expo module. Kotlin, Android
  only.
  - `CallCaptureModule.kt` — capability detection and `MediaRecorder` against
    `AudioSource.VOICE_CALL`, encoding AAC into MPEG-4 (`audio/mp4`, which the
    upload pipeline already accepts). Narrowband settings, because telephony
    is narrowband and a 44.1 kHz stereo file would be four times the size
    carrying no more conversation.
  - `CallCaptureService.kt` — a `microphone` foreground service, so capture
    survives the person returning to the call screen, which is the first thing
    anybody does after pressing record.
  - Manifest declares `CAPTURE_AUDIO_OUTPUT` and `READ_PHONE_STATE`.
- `apps/mobile/lib/call-capture.ts` — capability codes to sentences.
- The Calls tab shows a **Record this call** control, and on a device that
  cannot, says so and points at the share route.

Nothing falls back to the microphone. A recording of a room containing a
phone is a different artefact from a recording of a call, and returning one
while the caller asked for the other would be a falsehood carried by a
filename.

## Turning it on

Three ways, in increasing order of how much you have to own.

### 1. Magisk / KernelSU module — rooted devices

Package the APK as a module that installs to `/system/priv-app/TokTok/` and
ships a permission allowlist at
`/system/etc/permissions/privapp-permissions-toktok.xml`:

```xml
<permissions>
  <privapp-permissions package="com.toktok.app">
    <permission name="android.permission.CAPTURE_AUDIO_OUTPUT"/>
    <permission name="android.permission.CONTROL_INCALL_EXPERIENCE"/>
  </privapp-permissions>
</permissions>
```

Without the allowlist entry the device **refuses to boot** on a privileged app
declaring an un-allowlisted permission — that is the platform working as
designed, not a fault. SELinux labels must be right too
(`u:object_r:system_file:s0`).

Per-device work, and it voids most warranties.

### 2. Custom firmware

Same placement, done once in the build. Appropriate if you are already
flashing a fleet.

### 3. OEM integration

The only route that works on a device somebody bought in a shop. Tok-Tok
ships inside the firmware image, signed by the manufacturer. Commercial
agreement, long lead time, and how Xiaomi, Samsung and Google Dialer do it.

## Play Store

A build with this module **cannot be distributed on Play** — Play does not
accept apps declaring `signature|privileged` permissions they cannot hold, and
the 2022 policy targets this category directly.

Tok-Tok already ships as internal-distribution APKs via EAS, so Play policy
does not currently bind it. If Play distribution is ever wanted, this module
would need to be stripped from that build variant.

## What happens on a stock device

Exactly what should. `getAvailability()` returns

```json
{ "available": false, "reason": "not_privileged", "everPossible": false }
```

for the life of the install. The **Record this call** button is not rendered,
and the screen explains that Android does not permit it and that sharing a
recording from the phone's own call recorder gets the same transcript and
summary. No crash, no exception, no misleading button, and no microphone
recording labelled as a call.

The share-sheet import path is unchanged and remains the working route on
every device.

## Device and OEM dependence, once privileged

Being privileged is necessary and not always sufficient. Some OEM builds
remove the `VOICE_CALL` source, and some route only one direction of the call
into it. The module reports that separately as `source_unavailable` — the
install is privileged and the platform declined anyway — so the message can
say something different from "this is not a system app", which would be false.

Whether both directions are captured is ultimately a property of the modem and
the vendor's audio HAL, and can only be established by testing on the specific
handset.
