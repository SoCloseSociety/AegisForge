# AegisForge for Android

This phone's health, its battery, its settings and its storage, in one app and on the
home screen. The mobile companion to the AegisForge (`aegis`) system monitor.

- **On-device only.** No account, no server, no tracking. The network is used only when you
  look for an update.
- **Honest.** What the phone does not say is shown as `--`, never as a made-up number, and a
  curve is never drawn across a period without readings.
- **Zero third-party runtime dependencies.** The APK is a few hundred KB.
- **French and English**, folded and unfolded screens, large text.

## The pages

- **Home** -- a drawing of the phone. Touch the battery, the memory, the health shield, the
  storage or the settings to see its figure, its curve or what fills it, and the page that
  takes care of it. Below, only what needs doing.
- **Clean** -- old files by kind, with a preview of the biggest ones. Only what Android makes
  again by itself is ticked for you; an old installer or a `.bak` is yours to decide.
- **Battery** -- level and temperature over 24 hours or 7 days (one reading every 15
  minutes, kept 7 days), charge speed, health, what a full charge holds today, and the apps
  that are never put to sleep.
- **Settings** -- battery, screen, speed and security settings compared with what they
  should be, and why. Nothing changes without a tap, each change is read again, and one
  button puts all the original values back.
- **Menu** -- apps with their size, duplicates, updates, the automatic watch and live
  previews of the widgets.

### What the app may change

| Right | How it is given | What it opens |
|---|---|---|
| none | -- | reading, and a button that opens the right Android screen |
| Modify system settings | a switch in Android's settings | screen timeout, brightness |
| `WRITE_SECURE_SETTINGS` | once, from a computer: `aegis phone --allow-app` | the other settings of the list |

The list is data: `app/src/main/assets/phone_settings.json`, the same file as the desktop
`aegis phone` command (a test keeps them identical).

## The widgets

- **Health** -- the same mark as the app, the worst point in one line and a few figures.
- **One figure** -- battery, storage, memory or network, big.

Three sizes, three styles (dark, light, glass). Tap a card to refresh it.

## Cleaner (CCleaner-class, honest)

Beyond the widgets, the app has a **Cleaner**: a one-tap funnel that scans shared
storage for junk, groups it (temp & logs, thumbnail caches, leftover APKs, empty
folders, crash logs) with real sizes, and removes what you select. It also wipes
free space (overwrites it so deleted files are harder to recover).

Honest about Android's limits (no root), the same walls CCleaner's own Android app
hits:

- It CANNOT clear another app's cache (the OS blocks that since Android 6), update
  or uninstall other apps silently, or truly "free RAM". It never pretends to.
- It CANNOT reach another app's sandbox (`Android/data`, `Android/obb`) -- the OS
  blocks it, and the scanner refuses those paths anyway.
- Secure-wipe on flash storage raises the bar but is not a guarantee (wear
  levelling); the UI says so.

The cleaner needs **All Files Access** to scan shared storage; the widgets need
none. Nothing leaves the device. Every number reported is what was actually freed,
never an estimate. The delete/scan/shred logic is covered by off-device tests.

### Also

- **Smart Cleaning** -- an opt-in background scan (JobScheduler) that notifies you
  when junk builds past a threshold. It only notifies; it never deletes on its own.
- **Daily scan** -- an optional scan at a time you pick (AlarmManager), re-armed
  after a reboot. Same notify-only behaviour.
- **Apps & updates** -- installed apps sorted by size, with Store (opens the app's
  store page, where Update appears) and Uninstall (the system dialog). Android
  updates apps through the store, so the app never updates another app itself.
- **Duplicates** -- finds identical files (size, then SHA-256), keeps one per group
  and frees the rest, with guarded deletes.
- **Update AegisForge** -- the one feature that uses the network, and only on an
  explicit tap: it reads `update/version.json` over HTTPS, and if a newer build
  exists, downloads the APK from the project's public GitHub release, checks its
  SHA-256, and hands it to the system installer. Widgets and the cleaner stay
  fully offline. Android also refuses any build not signed by AegisForge.

To cut a release: build (`./build.sh`), publish the APK as a GitHub release asset
(`gh release create android-vX.Y.Z dist/aegisforge-N.apk`), then bump
`update/version.json` (versionCode, versionName, apkUrl, sha256) and push it.

## Build

Toolchain (the fleet's proven recipe): **AGP 8.9.3**, **Gradle 8.11.1** (the wrapper
fetches it), **JDK 17**, Android SDK with platform 35 + build-tools.

```bash
cd apps/android
./build.sh
# -> dist/aegisforge-<versionCode>.apk
```

`build.sh` picks a JDK 17 automatically (Android Studio's bundled JBR, or set
`JAVA17=/path/to/jdk17`), writes a git-ignored `local.properties` pointing at your
SDK (`ANDROID_HOME` overrides), runs the off-device unit tests, then assembles the
release APK.

Run just the logic tests: `./gradlew testReleaseUnitTest`.

## Signing

The release is signed with the **local debug keystore** (`~/.android/debug.keystore`).
That keystore is:

- **stable** across releases, so an already-installed phone can update with
  `adb install -r` instead of hitting `INSTALL_FAILED_UPDATE_INCOMPATIBLE`;
- **never committed** -- a keystore (or its password) in a public repo is a signing
  key exposed for the life of the git history. It stays under `~/.android/`.

AegisForge uses a **distinct application id** (`co.soclose.aegisforge`), so it never
conflicts with the fleet's own Android apps regardless of their keystore. If you cut
a real public release, create your own stable keystore outside the repo and point
`signingConfigs` at it; keep using the same one for every later release.

## Install on a phone (e.g. the Galaxy Fold)

```bash
adb install -r dist/aegisforge-<versionCode>.apk
```

Then long-press the home screen, choose **Widgets**, find **AegisForge**, and drop
the size you want. (Installing on a personal device is the owner's own action.)

## Layout

```
apps/android/
  settings.gradle  build.gradle  gradle.properties  version.properties  build.sh
  app/src/main/
    assets/phone_settings.json     # the settings list, shared with `aegis phone`
    java/co/soclose/aegisforge/
      Snapshot, BatteryInfo, Health, HealthCheck, Tune, History   # pure logic, tested off-device
      DeviceStats, BatteryReader, TuneStore, StorageMap, Thumbs    # reads and writes on the phone
      BaseActivity, Ui, GlyphView, ChartView, StorageBar           # the frame and the drawings
      Main, Cleaner, Battery, Tune, Menu, Apps, Duplicates, Updater (Activity)
      WidgetRender, HealthWidget, MetricWidget                     # the home-screen widgets
      clean/                                                       # scan, delete, duplicates, erase
  app/src/test/                    # off-device tests
```

A portability guard in the Python suite (`tests/test_android_widget.py`) checks
that every widget layout uses only RemoteViews-inflatable views and that the app
carries no em dash.
