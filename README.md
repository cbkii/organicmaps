<div align="center">

# 🗺️ Organic Maps In-Car

### Offline navigation for Android car head units

A free, open-source navigation app designed for driving, based on the [Organic Maps Project](https://organicmaps.app/).

[![Latest Release](https://img.shields.io/github/v/release/cbkii/organicmaps?label=Latest%20Release&color=blue)](https://github.com/cbkii/organicmaps/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/cbkii/organicmaps/total?color=brightgreen)](https://github.com/cbkii/organicmaps/releases)
![Android](https://img.shields.io/badge/Android-10+-3DDC84?logo=android&logoColor=white)
![Architecture](https://img.shields.io/badge/Architecture-ARM64-blue)
[![Licence](https://img.shields.io/badge/Licence-Apache%202.0-orange)](LICENSE)

### [⬇️ Download latest APK](https://github.com/cbkii/organicmaps/releases/latest)

[🌍 Organic Maps](https://organicmaps.app/) · [📦 All releases](https://github.com/cbkii/organicmaps/releases) · [🐛 Report an issue](https://github.com/cbkii/organicmaps/issues)

</div>

---

## 🚗 About

Organic Maps In-Car adapts Organic Maps for Android car head units and other fixed vehicle displays.

Enjoy offline maps, search and turn-by-turn navigation with larger controls, improved map visibility and features designed specifically for driving.

The app runs directly on your head unit without requiring a connected phone.

> [!NOTE]
> Organic Maps In-Car is an independent adaptation of the [Organic Maps Project](https://organicmaps.app/). It is not an official Organic Maps release or an Android Auto projection app.

## ✨ Features

### 🗺️ Offline maps and navigation

- Download maps for countries and regions worldwide.
- Search for addresses and places without an internet connection.
- Calculate routes and receive turn-by-turn directions offline.
- Save favourite places and manage bookmarks.
- Record and save journeys.
- Receive optional reminders when maps become outdated.

### 🚘 Designed for driving

- Large touchscreen buttons and simplified menus.
- Left-hand and right-hand drive layouts.
- Full-screen and compact dashboard layouts.
- Clearer directions, lane guidance and journey information.
- Current speed display and optional speed warnings.
- Adjustable map zoom and viewing angle.

### 🧭 Driving View

Follow your journey without entering a destination.

- Automatically follow your location and direction of travel.
- Activate Driving View manually or automatically while driving.
- Switch between overhead and angled map views.
- Automatically return to your location after browsing the map.
- Choose how the map appears at startup.

### 📍 Quick Destinations

Access frequently used destinations and nearby services directly from the map.

| | |
|---|---|
| 🏠 Home | 💼 Work |
| ⛽ Fuel stations | 🔋 EV charging |
| 🅿️ Parking | 🍴 Food |
| 🚻 Toilets | 🕘 Recent destinations |

Choose which shortcuts appear and save your preferred locations.

### 🛣️ Route management

- Simplified destination selection and route controls.
- Adjustable countdowns for automatic route preparation and navigation.
- Add stops and edit your journey.
- Resume previous journeys after short stops.
- Clear controls to start and end navigation.

### 🌗 Map appearance

- Improved contrast between roads, buildings, parks and water.
- Day and night map styles designed for vehicle displays.
- Automatic, scheduled or manual theme selection.
- Adjustable labels, map layers and measurement units.
- Reduced graphics settings for slower head units.

### 🔊 Voice guidance and alerts

- Spoken directions using Android text-to-speech.
- Adjustable guidance volume.
- Built-in offline voice clips and notification tones.
- Voice and sound testing.
- Automatic music volume adjustment with [Auxio-TS](https://github.com/cbkii/Auxio-TS).

Choose a backup sound mode when Android speech is unavailable.

| Mode | Behaviour |
|---|---|
| **Voice clips** | Built-in spoken instructions with supporting tones. |
| **All events** | Notification tones for navigation instructions and alerts. |
| **Alerts only** | Tones for speed cameras and GPS signal loss. |
| **Off** | No backup sounds. |

---

## 📥 Installation

| Requirement | Details |
|---|---|
| Operating system | Android 10+ |
| Architecture | ARM64 |
| Primary devices | Android car head units |
| Package name | `app.organicmaps.incar` |
| Root access | Not required |
| Internet connection | Required to download and update maps |

1. Download the [latest APK](https://github.com/cbkii/organicmaps/releases/latest).
2. Install the APK and open Organic Maps In-Car.
3. Grant location access.
4. Download the maps for your region.
5. Select a voice and test navigation audio.

You are ready to navigate offline.

### ⚙️ Recommended setup

| Setting | Recommended starting value |
|---|---|
| Follow my location when opening | On |
| Automatic Driving View | Automatic |
| Return after browsing the map | On |
| High-contrast map style | On |
| Map appearance | Follow system or scheduled |
| Navigation countdown | 10 seconds |
| Resume previous route for | 30 minutes |
| Backup guidance sounds | Voice clips |
| Reduce rendering load | On for slower devices |

### 🔊 Setting up voice guidance

1. Open **Settings → Navigation**.
2. Select an installed voice.
3. Adjust the guidance volume.
4. Select **Test Voice Directions**.
5. Choose your preferred backup sounds.

For spoken directions without internet access, install an offline voice in your Android speech engine or use the included backup voice clips.

---

## 🔗 Companion apps

Organic Maps In-Car works independently or alongside these projects.

| App | Integration |
|---|---|
| [🚘 TS18 Launcher](https://github.com/cbkii/ts-theme) | Compact dashboard navigation, full-screen maps and automatic startup. |
| [🎵 Auxio-TS](https://github.com/cbkii/Auxio-TS) | Automatically lowers music during directions and restores it afterwards. |

When using Auxio-TS, adjust the voice volume in Organic Maps and the remaining music volume in Auxio-TS.

## ℹ️ Compatibility

Development focuses on Android 10 head units, particularly Topway TS18 devices.

Some features depend on the installed hardware and manufacturer firmware.

- GPS accuracy depends on the receiver, antenna and available satellite signal.
- Voice quality depends on the installed speech engine.
- Bluetooth and radio audio mixing varies between head units.
- Automatic dashboard startup requires a compatible launcher.
- Offline maps require sufficient available storage.

> [!WARNING]
> **Upgrading from an older TESTING build?**
>
> Back up your bookmarks, saved places and offline maps first. Older builds with version code `2100000000` require a one-time downgrade that preserves app data. Cancel the installation if it requests data removal.

---

## 🐛 Support and feedback

Found a problem? [Open an issue](https://github.com/cbkii/organicmaps/issues/new).

Please include:

- Device model and Android version.
- Organic Maps In-Car version.
- Map region and map data version.
- Steps to reproduce the problem.
- Relevant screenshots or diagnostic information.

Please report issues specific to this edition in this repository.

## 🛠️ Developer documentation

This repository focuses on the Android In-Car edition. Selected improvements from the original Organic Maps project are incorporated while preserving vehicle-specific features.

- [Architecture](docs/ARCHITECTURE.md)
- [Build instructions](docs/BUILDING.md)
- [Repository scope](docs/REPOSITORY_SCOPE.md)
- [Physical device testing](docs/TS18_VALIDATION.md)
- [Upstream integration](docs/UPSTREAM.md)
- [Release workflow](docs/RELEASING.md)

---

## ❤️ Credits and licence

Organic Maps In-Car is built on the **[Organic Maps Project](https://organicmaps.app/)** and the work of its maintainers, contributors and wider open-source community.

The original project provides the mapping engine, offline search, routing, navigation and much of the application interface.

Map data is provided by [OpenStreetMap contributors](https://www.openstreetmap.org/copyright).

This independent project is not affiliated with or endorsed by Organic Maps.

### 💚 Support the original project

[🌍 Official website](https://organicmaps.app/) · [💻 Source code](https://github.com/organicmaps/organicmaps) · [❤️ Donate](https://organicmaps.app/donate/)

Source code is licensed under the [Apache License 2.0](LICENSE), subject to applicable third-party licences.

[Copyright notices](NOTICE) · [Map data licence](DATA_LICENSE.txt)
