// Show colour patches on one display and read each with ArgyllCMS spotread.
//
//   swift tools/measure.swift <display-id> [--native | --profile file.icc] [--ccss file.ccss] [--size points] [--surround level] R,G,B [R,G,B ...]
//   swift tools/measure.swift <display-id> --restore
//   swift tools/measure.swift <display-id> --assign file.icc
//   swift tools/measure.swift list
//
// Patch values are 0..1 in the display's own colour space, so macOS passes
// them through unconverted. Prints one JSON object describing the display,
// then one per patch.
//
// --native assigns plain Display P3 (no vcgt curve) to the display for the
// run; --profile assigns the given profile, to try a correction. Either way
// the display's original profile is assigned again at the end. --ccss passes a
// spectral correction for the display's technology to spotread. --surround
// sets the grey level (0..1) of the rest of the screen, which is black by
// default; panels that respond to how much of the screen is lit read
// differently with it. --observer picks the colour-matching functions spotread
// uses with a .ccss (1931_2 by default; 2015_2, 1964_10 and others).
//
// The gamma table is never set directly. On macOS 27.2 a table set with
// CGSetDisplayTransferBy* was left as all zeros (a black screen) when the
// process exited, and CGDisplayRestoreColorSyncSettings did not bring it
// back; assigning the profile again did. --restore does exactly that, for
// recovering a display by hand.
//
// --assign makes a profile the display's profile and leaves it that way.
// list prints one JSON object per display, with its assigned profile.

import AppKit
import ColorSync
import CoreGraphics
import Foundation

func fail(_ message: String) -> Never {
    FileHandle.standardError.write((message + "\n").data(using: .utf8)!)
    exit(1)
}

let usage = "usage: measure.swift list | <display-id> [--native | --profile file.icc | --restore | --assign file.icc] [--ccss file.ccss] [--size points] [--surround level] R,G,B ..."
var args = Array(CommandLine.arguments.dropFirst())

func customProfile(of display: CGDirectDisplayID) -> URL? {
    guard let id = CGDisplayCreateUUIDFromDisplayID(display)?.takeRetainedValue() else { return nil }
    let info = ColorSyncDeviceCopyDeviceInfo(kColorSyncDisplayDeviceClass.takeUnretainedValue(), id)?.takeRetainedValue() as NSDictionary?
    guard let custom = info?["CustomProfiles"] as? NSDictionary else { return nil }
    // Profiles are stored per display mode; the mode in use is the factory default's.
    let mode = (info?["FactoryProfiles"] as? NSDictionary)?["DeviceDefaultProfileID"]
    if let mode = mode, let url = custom[mode] as? URL { return url }
    return custom.allValues.compactMap { $0 as? URL }.first
}

if args == ["list"] {
    for screen in NSScreen.screens {
        guard let d = (screen.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value else { continue }
        let item: [String: Any] = [
            "id": d, "name": screen.localizedName, "vendor": CGDisplayVendorNumber(d),
            "product": CGDisplayModelNumber(d), "serial": CGDisplaySerialNumber(d),
            "main": CGDisplayIsMain(d) != 0, "profile": customProfile(of: d)?.path ?? "",
        ]
        let data = try! JSONSerialization.data(withJSONObject: item, options: [.sortedKeys])
        print(String(data: data, encoding: .utf8)!)
    }
    exit(0)
}
guard !args.isEmpty, let displayID = UInt32(args.removeFirst()) else { fail(usage) }
var temporary: URL? = nil
var restoreOnly = false
var permanent: URL? = nil
var ccss: String? = nil
var observer: String? = nil
var size: CGFloat = 600
var surround: CGFloat = 0
var patches: [[CGFloat]] = []
while !args.isEmpty {
    let a = args.removeFirst()
    if a == "--native" {
        temporary = URL(fileURLWithPath: "/System/Library/ColorSync/Profiles/Display P3.icc")
    } else if a == "--profile", !args.isEmpty {
        temporary = URL(fileURLWithPath: args.removeFirst()).standardizedFileURL
    } else if a == "--ccss", !args.isEmpty {
        ccss = args.removeFirst()
    } else if a == "--observer", !args.isEmpty {
        observer = args.removeFirst()
    } else if a == "--assign", !args.isEmpty {
        permanent = URL(fileURLWithPath: args.removeFirst()).standardizedFileURL
    } else if a == "--restore" {
        restoreOnly = true
    } else if a == "--size", !args.isEmpty, let s = Double(args.removeFirst()) {
        size = CGFloat(s)
    } else if a == "--surround", !args.isEmpty, let s = Double(args.removeFirst()) {
        surround = CGFloat(s)
    } else {
        let v = a.split(separator: ",").compactMap { Double($0) }.map { CGFloat($0) }
        if v.count != 3 { fail("bad patch: \(a)") }
        patches.append(v)
    }
}

// MARK: profile assignment

let deviceClass = kColorSyncDisplayDeviceClass.takeUnretainedValue()
guard let deviceID = CGDisplayCreateUUIDFromDisplayID(displayID)?.takeRetainedValue() else {
    fail("display \(displayID) not found")
}


/// Assign a profile to the display, or nil to go back to its factory profile.
@Sendable func assign(_ url: URL?) {
    let value: Any = url ?? kCFNull!
    let settings: [CFString: Any] = [
        kColorSyncDeviceDefaultProfileID.takeUnretainedValue(): value,
        kColorSyncProfileUserScope.takeUnretainedValue(): kCFPreferencesCurrentUser,
    ]
    if !ColorSyncDeviceSetCustomProfiles(deviceClass, deviceID, settings as CFDictionary) {
        fail("could not assign \(url?.path ?? "factory profile") to display \(displayID)")
    }
}

func tableIsBlack() -> Bool {
    var r = [CGGammaValue](repeating: 0, count: 256), g = r, b = r
    var n: UInt32 = 0
    CGGetDisplayTransferByTable(displayID, 256, &r, &g, &b, &n)
    return n > 0 && r[Int(n) - 1] == 0 && g[Int(n) - 1] == 0 && b[Int(n) - 1] == 0
}

let original = customProfile(of: displayID)

if restoreOnly || permanent != nil {
    let wanted = permanent ?? original
    if let p = permanent, !FileManager.default.fileExists(atPath: p.path) { fail("no such profile: \(p.path)") }
    assign(wanted)
    Thread.sleep(forTimeInterval: 1.5)
    print("assigned \(wanted?.lastPathComponent ?? "factory profile"); gamma table \(tableIsBlack() ? "is still all zeros" : "is loaded")")
    exit(tableIsBlack() ? 1 : 0)
}
if patches.isEmpty { fail(usage) }

func finish(_ code: Int32) -> Never {
    if temporary != nil {
        assign(original)
        Thread.sleep(forTimeInterval: 1.0)
    }
    exit(code)
}

signal(SIGINT, SIG_IGN)
signal(SIGTERM, SIG_IGN)
let signals = [SIGINT, SIGTERM].map { number -> DispatchSourceSignal in
    let source = DispatchSource.makeSignalSource(signal: number, queue: .global())
    source.setEventHandler { finish(130) }
    source.resume()
    return source
}

if let t = temporary {
    assign(t)
    RunLoop.current.run(until: Date().addingTimeInterval(2.0))  // let the screen pick up the new profile
}
if tableIsBlack() {
    assign(temporary ?? original)
    RunLoop.current.run(until: Date().addingTimeInterval(1.5))
    if tableIsBlack() { finish(1) }
}

// MARK: patches

let app = NSApplication.shared
app.setActivationPolicy(.accessory)

guard let screen = NSScreen.screens.first(where: {
    ($0.deviceDescription[NSDeviceDescriptionKey("NSScreenNumber")] as? NSNumber)?.uint32Value == displayID
}), let space = screen.colorSpace else {
    FileHandle.standardError.write("display \(displayID) has no screen\n".data(using: .utf8)!)
    finish(1)
}

print("{\"display\": {\"id\": \(displayID), \"name\": \"\(screen.localizedName)\", \"vendor\": \(CGDisplayVendorNumber(displayID)), \"product\": \(CGDisplayModelNumber(displayID)), \"serial\": \(CGDisplaySerialNumber(displayID))}}")
fflush(stdout)

func colour(_ v: [CGFloat]) -> NSColor {
    return NSColor(colorSpace: space, components: [v[0], v[1], v[2], 1], count: 4)
}

// A fixed backdrop keeps the average picture level steady between patches.
let backdrop = NSWindow(contentRect: screen.frame, styleMask: .borderless, backing: .buffered, defer: false)
backdrop.level = .screenSaver
backdrop.colorSpace = space
backdrop.backgroundColor = colour([surround, surround, surround])
backdrop.ignoresMouseEvents = true
backdrop.orderFrontRegardless()

let f = screen.frame
let rect = NSRect(x: f.midX - size / 2, y: f.midY - size / 2, width: size, height: size)
let patch = NSWindow(contentRect: rect, styleMask: .borderless, backing: .buffered, defer: false)
patch.level = NSWindow.Level(rawValue: NSWindow.Level.screenSaver.rawValue + 1)
patch.colorSpace = space
patch.backgroundColor = colour([0, 0, 0])
patch.ignoresMouseEvents = true
patch.orderFrontRegardless()

func spotread() -> (Y: Double, x: Double, y: Double)? {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
    p.arguments = ["spotread", "-x", "-y", "n", "-O"] + (ccss.map { ["-X", $0] } ?? []) + (observer.map { ["-Q", $0] } ?? [])
    p.standardInput = FileHandle.nullDevice
    let pipe = Pipe()
    p.standardOutput = pipe
    p.standardError = pipe
    do { try p.run() } catch { return nil }
    let killer = DispatchWorkItem { if p.isRunning { p.terminate() } }
    DispatchQueue.global().asyncAfter(deadline: .now() + 45, execute: killer)
    let text = String(data: pipe.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
    p.waitUntilExit()
    killer.cancel()
    guard let r = text.range(of: "Yxy: ") else { return nil }
    let n = text[r.upperBound...].split(whereSeparator: { " \n\r".contains($0) }).prefix(3).compactMap { Double($0) }
    return n.count == 3 ? (n[0], n[1], n[2]) : nil
}

DispatchQueue.global().async {
    var failed = false
    for v in patches {
        DispatchQueue.main.sync {
            patch.backgroundColor = colour(v)
            patch.display()
        }
        Thread.sleep(forTimeInterval: 2.0)  // let the panel settle
        let rgb = v.map { String(format: "%.5f", Double($0)) }.joined(separator: ", ")
        if let m = spotread() {
            print(String(format: "{\"rgb\": [%@], \"Y\": %.4f, \"x\": %.5f, \"y\": %.5f}", rgb, m.Y, m.x, m.y))
        } else {
            print("{\"rgb\": [\(rgb)], \"error\": \"no reading\"}")
            failed = true
        }
        fflush(stdout)
    }
    finish(failed ? 1 : 0)
}
app.run()
