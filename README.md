# minDisplayProfiles

Minimal display profiles for macOS: a profile that keeps a standard colour description and adds only a `vcgt` calibration curve, computed from colorimeter measurements. The curve is loaded into the GPU output, so it corrects white point and tone for every app, including ones that ignore the display's profile.

`KICKSTART.md` is the original handover note and is kept for history. This file describes the tool as it works now.

## What it can and cannot fix

- **Can:** white point, per-channel tone response, grey neutrality down the ramp.
- **Cannot:** primaries. A curve works on each channel separately. Pick the monitor mode whose gamut is right (for example a P3 preset) and let the curve do the rest.

## Requirements

- macOS, Xcode command line tools (`swift`), Python 3.9+ (standard library only).
- ArgyllCMS: `brew install argyll-cms`.
- A colorimeter ArgyllCMS supports. Developed with an X-Rite i1Display Pro (`i1Display3`).
- A spectral correction file (`.ccss`) for the panel. The DisplayCAL corrections database has many: <https://colorimetercorrections.displaycal.net/>. Files used so far are in `corrections/`.

## Target: D65 under the CIE 2015 observer

On narrow-spectrum panels (QD-OLED in particular), a white that measures as D65 with the default CIE 1931 observer looks green. Measuring with `--observer 2015_2` and aiming at D65 as that observer sees it (x 0.31345, y 0.33080) matched what a trained eye judged neutral, and made two different monitors match each other. `calibrate`, `refine` and `verify` pick the target for whichever observer the measurement used.

## Workflow

All commands are `python3 -m mindisplayprofiles <command>`. A measurement run shows patches on the display for about five minutes.

```sh
# 1. Find the display ID. Put the meter on the centre of that display.
python3 -m mindisplayprofiles displays

# 2. Measure the bare display (no curve).
python3 -m mindisplayprofiles measure --display 3 --ccss "corrections/<file>.ccss" \
    --observer 2015_2 --note "<monitor mode>" -o measurements/<model>-<serial>/<date>-native-2015.json

# 3. Build a profile from it.
python3 -m mindisplayprofiles calibrate measurements/.../<date>-native-2015.json \
    --name "<Short name>" -o "profiles/<model>/<Short name>.icc"

# 4. Measure through the profile and look at the errors.
python3 -m mindisplayprofiles measure --display 3 --ccss "corrections/<file>.ccss" \
    --observer 2015_2 --profile "profiles/<model>/<Short name>.icc" -o measurements/.../<date>-pass1.json
python3 -m mindisplayprofiles verify measurements/.../<date>-pass1.json

# 5. Refine from those readings, then repeat step 4. One pass is usually enough in SDR, two in HDR.
python3 -m mindisplayprofiles refine measurements/.../<date>-native-2015.json \
    measurements/.../<date>-pass1.json --profile "profiles/<model>/<Short name>.icc"

# 6. Install and assign.
python3 -m mindisplayprofiles install "profiles/<model>/<Short name>.icc" --display 3
```

### HDR

With HDR on, macOS switches the display to its factory profile, sends raw pixel values to the panel's full native gamut, and still applies the `vcgt` curve. So an HDR profile is the factory profile plus a curve measured with HDR on:

```sh
python3 -m mindisplayprofiles calibrate measurements/.../<date>-hdr-native-2015.json \
    --base "/Library/ColorSync/Profiles/Displays/<factory profile>.icc" \
    --name "<Short name> HDR" -o "profiles/<model>/<Short name> HDR.icc"
```

Measure, refine and install as above. macOS resets the profile when HDR is toggled, so re-assign after switching modes. Highlights above SDR white have not been measured.

### Other commands

- `assign <name> --display N`: switch a display to an installed profile without touching the profile list.
- `uninstall <name>`: remove an installed profile (refuses one that is in use).
- `retarget`: copy a finished profile to a different target white without re-measuring.
- `tag --like <factory profile>`: copy a display's identity tag into a profile so macOS lists it under that display.
- `measure --between`: read greys halfway between the calibration steps, as an independent check.
- `measure --surround 0.5`: use a grey surround instead of black.
- `build --white x y`: straight-line curves from an assumed native white, with no measurement.

## Things that cost time

- **Never set the gamma table directly.** On macOS 27.2 a table set with `CGSetDisplayTransferBy*` was left as all zeros (a black screen) when the process exited. The helper only ever assigns profiles. If a display goes black: `swift tools/measure.swift <display-id> --restore`.
- **New profiles do not appear in menus** until the per-user ColorSync agent is restarted (`install` and `uninstall` do this) and the app showing the menu is quit and reopened. Restarting the agent while System Settings is open can leave it with a short list until it is reopened.
- **Profile names:** macOS menus prefer Apple's `dscm` tag over `desc`. The builder renames both.
- **Display sleep ruins a run.** `measure` holds the display awake and rejects runs where grey readings do not rise with level.
- **Dark greys need the refinement pass.** Both monitors measured green below about 12% signal after the first build.

## Monitors done

| Monitor | Mode | Profile | Result |
|---|---|---|---|
| Dell Alienware AW3225QF | Creator, DCI-P3, gamma 2.2, SDR | `AW P3 D65 CIE2015` | greys within 0.0012 of target, tone within 1% of sRGB above 5% |
| Dell Alienware AW3225QF | HDR | `AW HDR D65 CIE2015` | greys within 0.0015 from 12% signal up |
| Dell S3225QC | Display P3 preset, SDR | `S32QC P3 D65 CIE2015` | greys within 0.0025 from 6% signal up |
| Dell S3225QC | HDR | `S32QC HDR D65 CIE2015` | greys within 0.003 from 6% signal up |

Raw readings for every run are in `measurements/`.

## Tests

```sh
python3 -m unittest discover -s tests
```
