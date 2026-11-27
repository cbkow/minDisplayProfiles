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

## Target: the QD-OLED white

On narrow-spectrum panels (QD-OLED in particular), a white that measures as D65 with the default CIE 1931 observer looks green. The target used here was reached in three steps:

1. **Measure with the CIE 2015 observer** (`--observer 2015_2`). D65 as that observer sees it (x 0.31345, y 0.33080) is much closer to neutral, and it is what the tool aims at by default.
2. **Remove the remaining green by eye.** Dark greys still looked green-teal at that white although the meter read them neutral. A white 0.005 higher in x fixed that; it was bracketed by eye on both axes.
3. **Check with a rested eye.** The next morning that white looked a hint magenta, and a step of about 0.001 towards yellow-green settled it. Smaller differences than that could not be told apart.

The result is **x 0.3180, y 0.3320 under the CIE 2015 observer**, selected with `--qd-oled` on `calibrate`, `refine` and `verify`. It is a judgement by one trained eye on two Dell QD-OLED monitors, and it is the starting point for other QD-OLED panels; expect to re-check by eye on a different panel type.

For comparison, in CIE 1931 numbers on the AW3225QF: the step-2 white measured x 0.3139, y 0.3222, which is the colour temperature of D65 moved 0.004 (in u,v) towards pink. Sony's published white offset for its OLED mastering monitors (x 0.3067, y 0.3180) is the same distance from D65, but in a bluer direction. The step-2 white also lies within 0.001 of where Apple's CMF 2026 would put D65 for Apple's reference primaries, by a calculation that is ours, not Apple's.

To aim at any other white, use `--target-white X Y`, or `retarget` to move a finished profile without re-measuring.

## Workflow

All commands are `python3 -m mindisplayprofiles <command>`. A measurement run shows patches on the display for about five minutes.

```sh
# 1. Find the display ID. Put the meter on the centre of that display.
python3 -m mindisplayprofiles displays

# 2. Measure the bare display (no curve).
python3 -m mindisplayprofiles measure --display 3 --ccss "corrections/<file>.ccss" \
    --observer 2015_2 --note "<monitor mode>" -o measurements/<model>-<serial>/<date>-native-2015.json

# 3. Build a profile from it.
python3 -m mindisplayprofiles calibrate measurements/.../<date>-native-2015.json --qd-oled \
    --name "<Short name>" -o "profiles/<model>/<Short name>.icc"

# 4. Measure through the profile and look at the errors.
python3 -m mindisplayprofiles measure --display 3 --ccss "corrections/<file>.ccss" \
    --observer 2015_2 --profile "profiles/<model>/<Short name>.icc" -o measurements/.../<date>-pass1.json
python3 -m mindisplayprofiles verify measurements/.../<date>-pass1.json --qd-oled

# 5. Refine from those readings, then repeat step 4. One pass is usually enough in SDR, two in HDR.
python3 -m mindisplayprofiles refine measurements/.../<date>-native-2015.json \
    measurements/.../<date>-pass1.json --qd-oled --profile "profiles/<model>/<Short name>.icc"

# 6. Install and assign.
python3 -m mindisplayprofiles install "profiles/<model>/<Short name>.icc" --display 3
```

### HDR

With HDR on, macOS switches the display to its factory profile, sends raw pixel values to the panel's full native gamut, and still applies the `vcgt` curve. So an HDR profile is the factory profile plus a curve measured with HDR on:

```sh
python3 -m mindisplayprofiles calibrate measurements/.../<date>-hdr-native-2015.json --qd-oled \
    --base "/Library/ColorSync/Profiles/Displays/<factory profile>.icc" \
    --name "<Short name> HDR" -o "profiles/<model>/<Short name> HDR.icc"
```

Measure, refine and install as above. macOS resets the profile when HDR is toggled, so re-assign after switching modes. Highlights above SDR white have not been measured.

### Other commands

- `assign <name> --display N`: switch a display to an installed profile without touching the profile list.
- `uninstall <name>`: remove an installed profile (refuses one that is in use).
- `retarget`: copy a finished profile to a different target white without re-measuring.
- `primaries <1931 measurement> --profile <finished profile> --name <new name>`: copy a profile, replacing the nominal P3 primaries with the display's measured ones, for a monitor used in its native gamut. The curve is unchanged, so greys and unmanaged apps look the same; colour-managed apps then correct for the real primaries. The measurement must be taken through the finished profile with `--observer 1931_2`.
- `tag --like <factory profile>`: copy a display's identity tag into a profile so macOS lists it under that display.
- `measure --between`: read greys halfway between the calibration steps, as an independent check.
- `measure --surround 0.5`: use a grey surround instead of black.
- `build --white x y`: straight-line curves from an assumed native white, with no measurement.

## Things that cost time

- **Never set the gamma table directly.** On macOS 27.2 a table set with `CGSetDisplayTransferBy*` was left as all zeros (a black screen) when the process exited. The helper only ever assigns profiles. If a display goes black: `swift tools/measure.swift <display-id> --restore`.
- **New profiles do not appear in menus** until the per-user ColorSync agent is restarted (`install` and `uninstall` do this) and the app showing the menu is quit and reopened. Restarting the agent while System Settings is open can leave it with a short list until it is reopened.
- **Profile names:** macOS menus prefer Apple's `dscm` tag over `desc`. The builder renames both.
- **Vendor display software can switch the profile back.** Dell Display and Peripheral Manager (DDPM) re-assigned its own profile part-way through runs on the U3225QE: readings through a new profile went back to the bare display's after about a minute, and a "bare" run showed washed-out primaries. Quit or uninstall it before measuring, and check `displays` after a run.
- **Display sleep ruins a run.** `measure` holds the display awake and rejects runs where grey readings do not rise with level.
- **Dark greys need the refinement pass.** Both monitors measured green below about 12% signal after the first build.

## Monitors done

| Monitor | Mode | Profile | Result |
|---|---|---|---|
| Dell Alienware AW3225QF | Creator, DCI-P3, gamma 2.2, SDR | `AW P3` | white within 0.0002; greys within 0.0025 from 5% signal up |
| Dell Alienware AW3225QF | HDR | `AW HDR` | white within 0.0006; greys within 0.0023 from 5% signal up |
| Dell S3225QC | Display P3 preset, SDR | `S32QC P3` | white within 0.0002; greys within 0.002 from 3% signal up |
| Dell S3225QC | HDR | `S32QC HDR` | white within 0.0012; greys within 0.005 from 5% signal up |
| Dell U3223QE (IPS Black) | Custom Color, white pre-set with the monitor's RGB gains, SDR | `U32QE P3` | white within 0.0004; greys within 0.002 from 3% signal up |
| Dell U3223QE (IPS Black) | same | `U32QE Native` | the same curve, describing the measured primaries |
| Philips 27E1N8900 (RGB OLED) | Native, SDR | `PHL Native` | white within 0.0009; greys within 0.002 from 3% signal up, except 0.0035 at 6%; describes the measured primaries |
| Philips 27E1N8900 (RGB OLED) | HDR | `PHL HDR` | white within 0.0007; greys within 0.0055 from 3% signal up |
| Dell U3225QE (IPS Black) | Display P3 preset, SDR | `U3225QE P3` | white within 0.0001; greys within 0.0012 from 3% signal up |

All aim at the QD-OLED white. On the U3223QE and the Philips that is the same number on a different spectrum; both were judged good by eye, though not yet side by side with a QD-OLED.

Both of those monitors force a dark gamma (2.6) in their DCI-P3 preset, so they are used in their native-gamut mode (Custom Color on the Dell, Native on the Philips) and the `primaries` command writes the measured primaries into the profile. In CIE 1931 the U3223QE's are R 0.677/0.312, G 0.271/0.682, B 0.148/0.051, close to P3's 0.680/0.320, 0.265/0.690, 0.150/0.060, so it also has a nominal-P3 profile. The Philips' green (0.228/0.713) is far outside P3, so it has only the measured one.

The U3225QE's Display P3 preset keeps a 2.2 gamma, so it is used as is. Through the finished profile its primaries measure R 0.676/0.316, G 0.266/0.686, B 0.150/0.060 in CIE 1931, close enough to P3 that it has only the nominal-P3 profile.

Earlier profiles (`D65 CIE2015`, `GreenFix`) were steps 1 and 2 above and have been removed; their measurements are kept.

In HDR the S3225QC's readings fall into two states about 0.004 apart in x, and refining flips between them, so its HDR profile cannot be made tighter than about 0.005.

The Philips in HDR responds in coarse steps: some grey levels read identically through different curves, and others jump by about 0.005. A second refine and a curve halfway between two passes were no better, so its HDR profile is the first refine. Its darkest step (3% signal) is also about 11% too bright in HDR, which a curve cannot lower without crushing the steps below it.

Raw readings for every run are in `measurements/`.

## Tests

```sh
python3 -m unittest discover -s tests
```
