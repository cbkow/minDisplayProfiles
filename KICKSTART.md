# minDisplayProfiles: kickstart

> Historical note: this is the original handover from before the repo existed. Several things in it were later measured and turned out differently. See `README.md` for how the tool works now.

This document hands a prototype over to a fresh session. It records what the project is for, what has been built and tested so far, what is known versus assumed, and what to do next. Nothing in this repo exists yet apart from this file.

## What this project is

A small tool that makes a monitor behave as a true Display P3 display on macOS, by generating a minimal ICC profile: Apple's own `Display P3.icc` plus a calibration curve that corrects the monitor's white point.

"Minimal" is the point. The profile's colour description stays identical to Display P3. Only a `vcgt` tag (the calibration curve macOS loads into the GPU output) is added.

## Why it is needed

- After Effects, in the user's setup, sends Display P3 values to the screen without consulting the monitor's profile. A normal ICC profile that merely describes the monitor does nothing for it.
- Many monitors have no real Display P3 preset. Their "DCI-P3" modes target the cinema standard, with a different white point and sometimes 2.6 gamma.
- A `vcgt` curve is applied by macOS to every pixel from every app, so it corrects the picture even for apps that ignore the profile. That is the mechanism this project relies on.

## The first target

| Item | Value |
|---|---|
| Monitor | Dell Alienware AW3225QF (32" 4K QD-OLED) |
| Monitor mode | Creator, colour space DCI-P3, gamma 2.2, SDR |
| Mac | Apple M5 Max, macOS 27.2.1 (build 26B131) |
| Display tool in use | BetterDisplay |
| Goal | The monitor plus curve should match macOS Display P3: P3 primaries, D65 white, sRGB tone curve |

Other displays seen on this machine, from the system's per-display profile folder: built-in Liquid Retina XDR, Dell S3225QC, Dell U3223QE, Philips 27E1N8900. None has been worked on.

## What is known about the monitor mode

From Dell's user guide and XDA's review (not measured by us):

- Creator mode offers sRGB or DCI-P3 as the colour space, and gamma from 1.8 to 2.6 (default 2.2).
- The DCI-P3 preset targets the cinema white, not D65.
- Creator mode has no RGB gain controls, so the white cannot be corrected on the monitor.
- XDA's unit measured about 6100K. Which mode that was measured in is unclear.

Igor's Lab has detailed measurements of this mode but the site refused automated access:
https://igorslab.de/en/the-dell-alienware-aw3225qf-in-the-test-again-a-240-hz-uhd-qd-oled-yes-but-this-time-curved/6

## Results so far

Four profiles were built and compared by eye against the MacBook screen. Each assumes a different native white for the monitor and corrects it to D65.

| Profile | Assumed monitor white (x, y) | Signal level at full white (R / G / B) | Peak brightness kept | By-eye result |
|---|---|---|---|---|
| AW P3 DCI | 0.3140, 0.3510 (DCI white) | 97.7% / 92.0% / 100% | 86.9% | further off than D60 |
| AW P3 D60 | 0.32168, 0.33767 (D60) | 94.8% / 96.6% / 100% | 92.3% | closer, but too green |
| AW P3 D60 g25 | 0.31976, 0.34100 (25% toward DCI) | 95.5% / 95.4% / 100% | 90.9% | closer than D60 |
| AW P3 D60 g50 | 0.31784, 0.34434 (50% toward DCI) | 96.2% / 94.3% / 100% | 89.6% | **closest on a second look** |

Working estimate of the monitor's native white in this mode: about x 0.318, y 0.344. This is an eyeball result on one unit, not a measurement.

## Method

1. Build the RGB-to-XYZ matrix for P3 primaries with the monitor's assumed native white.
2. Solve for the linear RGB that produces D65 on that monitor, and normalise so the largest channel is 1.0. These are the per-channel gains.
3. Convert each gain to a signal-domain scale with `gain ** (1 / 2.2)`, since the monitor applies a 2.2 gamma.
4. Write a 256-entry, 16-bit `vcgt` table per channel: `out = in * scale`.
5. Copy `Display P3.icc`, replace its name, append the `vcgt` tag.

Constants used:

- P3 primaries: R (0.680, 0.320), G (0.265, 0.690), B (0.150, 0.060)
- D65: (0.3127, 0.3290)

### Known simplification

The curve only moves the white point. Display P3 uses the sRGB tone curve, which differs from a pure 2.2 gamma in the darkest tones. If the monitor follows pure 2.2 in this mode, deep shadows are marginally darker than true Display P3. XDA found the monitor follows the sRGB curve in Creator sRGB even with 2.2 selected; whether the DCI-P3 setting does the same is unknown. The same `vcgt` table could correct this once the real response is measured.

## ICC details that mattered

- **Base file:** `/System/Library/ColorSync/Profiles/Display P3.icc`, ICC v4.0, tags `desc cprt wtpt rXYZ gXYZ bXYZ rTRC chad bTRC gTRC`. The three TRC tags share one data block.
- **Adding a tag** means rebuilding the tag table, because every offset shifts. Data blocks must be 4-byte aligned, and the size field at bytes 0–3 updated.
- **Name:** the `desc` tag is type `mluc`. The prototype replaces it with a single `enUS` record. This is the name System Settings and BetterDisplay show, so keep it short.
- **`vcgt` table layout:** signature `vcgt`, 4 reserved bytes, type `0` (table) as uint32, then channels `3`, entry count `256`, entry size `2` as uint16 each, then the red, green and blue tables as big-endian uint16.
- **Profile ID (bytes 84–99):** left as zeros. `sips --verify` then reports "Header message digest (MD5) is missing", the same note Apple's own `Display P3.icc` gets. Writing the MD5 computed per the ICC spec made `sips` report it as "not correct", so zeros are the safer choice until that is understood.
- **Verification used:** `sips --verify <file>`, plus `ColorSyncProfileVerify` from Swift, which returned true with no errors or warnings.

## macOS behaviour that cost time

- **Profile folders.** macOS lists display profiles from `~/Library/ColorSync/Profiles/` and `/Library/ColorSync/Profiles/Displays/`. The second needs admin rights to delete from. Installing the same profile in both makes it appear twice.
- **The Adobe folder is not a display-profile location** for System Settings, even though `/Library/ColorSync/Profiles/` contains symlinks into it. Profiles placed in `/Library/Application Support/Adobe/Color/Profiles/` show up in Adobe apps' menus instead.
- **Stale list cache.** New profiles did not appear until the cached list at `$(getconf DARWIN_USER_CACHE_DIR)com.apple.colorsync.profiles.501` was moved aside and rebuilt. After that, apps still had to be quit and reopened. `~/Library/ColorSync/` did not exist before this work, which may be why the cache did not notice it.
- **`ColorSyncIterateInstalledProfiles` from a command-line Swift script** returned only 15 profiles and omitted the home folder, the Displays folder and the Adobe folder. It is not a reliable check of what System Settings will list. Reading the cache file with `strings` was.
- **SDR only.** The curve is assumed not to apply the same way in HDR mode. Untested.

## Reference profiles decoded

All share the P3 primaries above. None contains a `vcgt` tag.

| Profile | Location | White (x, y) | Tone curve |
|---|---|---|---|
| Display P3.icc | /System/Library/ColorSync/Profiles | 0.3127, 0.3290 (D65) | sRGB curve |
| DCI(P3) RGB.icc | /System/Library/ColorSync/Profiles | 0.3140, 0.3510 (DCI white) | gamma 2.6 |
| DCI_P3.icc | Adobe profiles folder | 0.3217, 0.3378 (D60, named "P3 D60 Gamma 2.6") | gamma 2.6 |
| DCIP3_D65.icc | Adobe profiles folder | 0.3127, 0.3290 (D65) | gamma 2.6 |
| P3D65g24.icc | Adobe profiles folder | D65 | gamma 2.4, 100-nit reference white (read from a raw dump, not decoded with the script) |

## Where things are now

- **Installed:** the four profiles above, in `~/Library/ColorSync/Profiles/`.
- **Source copies:** `/Users/chris/Documents/aeScriptsLic/AW3225QF-profiles/`. That folder belongs to an unrelated project; move the profiles here.
- **Prototype script:** reproduced in the appendix. The original lives in a temporary session folder and may be gone.

## Next steps

1. **Measure instead of guessing.** Use a colorimeter to read the monitor's native white (x, y), its three primaries, and its tone response in Creator / DCI-P3 / gamma 2.2. Then compute the curve from the measurement.
   - Colorimeters need a QD-OLED spectral correction to be accurate on this panel. Which colorimeter the user has is not yet known.
   - The original DisplayCAL is abandoned and does not run on Apple Silicon; the Python 3 fork does. Untested on macOS 27.
   - Sanity check: a measured white near x 0.318, y 0.344 would agree with the by-eye result.
2. **Turn the prototype into a tool.** Inputs: measured (or assumed) native white, optionally measured primaries and gamma, a target (Display P3 first; P3-D65 gamma 2.4 is a plausible second), and a short profile name. Output: one `.icc`.
3. **Handle the tone curve.** Decide from measurement whether the curve should also map the monitor's response onto the sRGB curve.
4. **Install and uninstall commands** that put the profile in `~/Library/ColorSync/Profiles/`, reset the list cache, and avoid duplicates.
5. **Tests.** Round-trip a generated profile through a parser; check the gain maths against the table in "Results so far"; check `sips --verify` output.
6. **Resolve the profile ID question** (why the spec MD5 is rejected by `sips`).

## Appendix: prototype script

Run as `python3 build_icc.py <output-folder>`. Edit the `for label,white in (...)` line to change the assumed whites and names.

```python
import struct,sys,os
SRC="/System/Library/ColorSync/Profiles/Display P3.icc"
OUT=sys.argv[1]
def inv(m):
    a,b,c,d,e,f,g,h,i=[x for r in m for x in r]
    det=a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g)
    return [[(e*i-f*h)/det,(c*h-b*i)/det,(b*f-c*e)/det],[(f*g-d*i)/det,(a*i-c*g)/det,(c*d-a*f)/det],[(d*h-e*g)/det,(b*g-a*h)/det,(a*e-b*d)/det]]
def mul(m,v): return [sum(m[r][k]*v[k] for k in range(3)) for r in range(3)]
def XYZ(x,y): return [x/y,1.0,(1-x-y)/y]
PR=[(0.680,0.320),(0.265,0.690),(0.150,0.060)]
def rgbmatrix(white):
    P=[XYZ(*p) for p in PR]
    M=[[P[c][r] for c in range(3)] for r in range(3)]
    S=mul(inv(M),XYZ(*white))
    return [[M[r][c]*S[c] for c in range(3)] for r in range(3)]
D65=(0.3127,0.3290)
def gains(monwhite):
    g=mul(inv(rgbmatrix(monwhite)),XYZ(*D65)); m=max(g); g=[x/m for x in g]
    Y=sum(rgbmatrix(monwhite)[1][c]*g[c] for c in range(3))
    return g,Y
def mluc(text):
    t=text.encode('utf-16-be')
    return b'mluc'+b'\0'*4+struct.pack('>II',1,12)+b'enUS'+struct.pack('>II',len(t),28)+t
def vcgt(g):
    b=b'vcgt'+b'\0'*4+struct.pack('>IHHH',0,3,256,2)
    for ch in range(3):
        k=g[ch]**(1/2.2)
        b+=b''.join(struct.pack('>H',round(min(1.0,i/255*k)*65535)) for i in range(256))
    return b
src=open(SRC,'rb').read()
n=struct.unpack('>I',src[128:132])[0]
ents=[struct.unpack('>4sII',src[132+12*k:144+12*k]) for k in range(n)]
for label,white in (("DCI",(0.314,0.351)),("D60",(0.32168,0.33767)),
                    ("D60 g25",(0.31976,0.34100)),("D60 g50",(0.31784,0.34434))):
    g,Y=gains(white)
    name="AW P3 %s"%label
    tags=[]  # (sig, key, data)
    for sig,off,size in ents:
        if sig==b'desc': tags.append((sig,('new','desc'),mluc(name)))
        else: tags.append((sig,(off,size),src[off:off+size]))
    tags.append((b'vcgt',('new','vcgt'),vcgt(g)))
    base=132+12*len(tags); body=b''; where={}; table=b''
    for sig,key,data in tags:
        if key not in where:
            while (base+len(body))%4: body+=b'\0'
            where[key]=(base+len(body),len(data)); body+=data
        table+=struct.pack('>4sII',sig,*where[key])
    while (base+len(body))%4: body+=b'\0'
    hdr=bytearray(src[:128]); hdr[84:100]=b'\0'*16
    out=bytes(hdr)+struct.pack('>I',len(tags))+table+body
    out=struct.pack('>I',len(out))+out[4:]
    p=os.path.join(OUT,name+".icc"); open(p,'wb').write(out)
    print(name,"| linear gains R %.4f G %.4f B %.4f | signal R %.1f%% G %.1f%% B %.1f%% | peak brightness kept %.1f%%"%(g[0],g[1],g[2],*[100*x**(1/2.2) for x in g],100*Y))
```
