# Titans Shell - Privacy Audit Report

**Date:** November 13, 2026 (network list updated December 23, 2026; administrator rights updated December 25, 2026; password keyboard added December 27, 2026)  
**Status:** ✅ COMPLIANT - All implemented features align with privacy-first principles

## Executive Summary

A comprehensive audit of all 62 implemented features in Titans Shell shows **zero privacy breaches**. All implemented features respect user privacy and contain no invasive surveillance, tracking, telemetry, or forced authentication mechanisms.

---

## Detailed Audit Results

### 1. Update System (Application/ui/Settings/About Device/Updates.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ Arch package checks and installation remain user-initiated; system changes require confirmation
- ✅ The shell checks the selected public GitHub branch after startup and every six hours (`Stable` by default, configurable to `Beta`)
- ✅ Background checks make unauthenticated requests for public commit and shell-file hash data; no account, device, or usage data is sent
- ✅ A desktop notification is shown for a newly detected shell update when `notify-send` is available
- ✅ Downloading and applying a shell update requires a separate confirmation
- ✅ ZIP installs validate the downloaded files against GitHub's tree hashes before applying them
- ✅ Git checkouts with local changes are not modified; clean checkouts switch only to the selected `Stable`, `Beta`, or user-entered `Custom` public repository and branch
- ✅ No forced or automatic update installation, telemetry, or usage tracking

---

### 2. Weather Widget (Application/core/weather.py)
**Status:** ✅ SAFE  
**Risk Level:** None (Third-party API is privacy-respecting)

**Findings:**
- ✅ Uses open-meteo.com (privacy-friendly, open-source weather API)
- ✅ No API keys required (anonymous requests)
- ✅ Only contacted after a city and country are entered; the city and country text is sent to open-meteo's geocoding API to find the location
- ✅ No user tracking or profiling
- ✅ No analytics or behavior collection
- ✅ Optional feature (clear the city and country to stop requests)

**Note:** open-meteo is recommended by privacy advocates as a Google Maps/OpenWeatherMap alternative.

---

### 3. System Diagnostics & Monitoring (Application/ui/Settings/TaskManager/Overview.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ All data sourced from local `/proc/` filesystem
- ✅ Real-time CPU, Memory, GPU, Network monitoring
- ✅ No historical logging or persistent storage
- ✅ Display-only UI (no background collection)
- ✅ No external transmission of metrics
- ✅ No performance profiling uploads
- ✅ No crash dump collection

**Code Review:** Reads `/proc/stat`, `/proc/meminfo`, `/proc/net/dev` only - all local Linux kernel interfaces.

---

### 4. Bluetooth Manager (Application/core/battery.py + BluetoothSettings.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ Local device management only
- ✅ Uses standard Linux Bluetooth APIs
- ✅ No external device tracking
- ✅ No pairing data sent to cloud
- ✅ No behavior profiling

---

### 5. Package Management (Application/core/packages.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ Direct pacman integration (Arch Linux)
- ✅ Administrator rights only through one root-owned helper with a fixed list of jobs (`packaging/admin/titans-helper`); Titans cannot run any other command as root and never sees or stores the administrator password
- ✅ The helper reads nothing from the user's home and sends nothing anywhere; pacman contacts the configured Arch mirrors
- ✅ Requests for administrator jobs are noted in a local audit log that stays on this PC
- ✅ All operations local to system
- ✅ No custom analytics on packages
- ✅ No usage tracking of installed software

---

### 6. Network Information (Application/core/network_info.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ Queries NetworkManager (local)
- ✅ WiFi SSID and signal strength display
- ✅ No external network data collection
- ✅ No ISP/connection profiling

---

### 7. Clock (Application/core/time_sync.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ Sends an anonymous SNTP request to the configured time server (`nz.pool.ntp.org` by default) at startup, every 30 minutes, and when Date & Time settings are saved
- ✅ The request contains no account, device, or usage data; the server sees the request IP

---

### 8. Titans Cast Receiver (Application/core/titans_cast.py)
**Status:** ✅ SAFE (user-started)  
**Risk Level:** Low

**Findings:**
- ✅ Runs only after the user selects **Start receiver**, or at startup when the user turns on **Start the receiver when Titans starts**; a receiver Titans started stops when Titans closes
- ✅ Titans talks to the receiver only over its local Unix socket (status every 5 seconds) and reads/writes its local config file for the receiver name
- ⚠️ While running, the receiver advertises itself on the local network (mDNS, DIAL) so Cast senders can find it

---

### 9. Password Keyboard (Application/core/password_windows.py)
**Status:** ✅ SAFE  
**Risk Level:** None

**Findings:**
- ✅ A small script in KWin tells Titans only that a password window opened, came to the front or closed; it sends no title, text or key press
- ✅ Typed keys go straight to the password window, and only while it is in front; Titans does not keep, show or log them
- ✅ Everything stays on this PC; the script is removed from KWin when Titans closes
- ✅ Optional (Settings > Controller > Passwords, or the On-Screen Keyboard module)

---

### 10. All Other Implemented Features

| Feature | Status | Notes |
|---------|--------|-------|
| WiFi Display Widget | ✅ Safe | Local nmcli queries only |
| Notification Inbox | ✅ Safe | Keeps the text of the latest 200 desktop notifications on this PC, readable only by this user, while Titans runs; never sent anywhere. Turn off **Notification Inbox** in Modules to stop it, and use **Clear All** to erase it |
| Control Centre button | ✅ Safe | Watches the controller's buttons while Titans runs; nothing is stored |
| Performance display | ✅ Safe | Figures stay on this PC; FPS measurements are kept in memory only and erased at the next app start |
| Settings Panels | ✅ Safe | Local config files only |
| Theme Customization | ✅ Safe | Local theme data |
| Controller Remapping | ✅ Safe | Local input mapping |
| Keyboard Shortcuts | ✅ Safe | Local configuration |
| Display Widgets | ✅ Safe | Local UI only |
| Battery Monitoring | ✅ Safe | Local hardware APIs |
| File Management | ✅ Safe | Local file operations |

---

## What Would Breach Privacy

These features are **explicitly NOT implemented** per privacy principles:

❌ **Application Usage Tracking** - Launch history, activity monitoring  
❌ **Telemetry/Analytics** - Event logging, crash reporting to external services  
❌ **Surveillance** - Screen recording, activity logging, behavior profiling  
❌ **Forced Updates** - Automatic update installation without user consent  
❌ **Forced Authentication** - Mandatory sign-in requirements  
❌ **Activity Monitoring** - User behavior tracking, time-on-task  
❌ **Diagnostic Collection** - Auto-collection of logs, system info  
❌ **Cloud Sync** - Forced sync of user data to external servers  

---

## Privacy-First Principles Verification

✅ **Limited, transparent external communication**  
- The shell makes periodic unauthenticated requests to GitHub for public update metadata
- The clock queries the configured NTP server; weather (when configured) queries open-meteo
- Website shortcuts open the configured sites in Firefox, which then contacts those sites
- No account, device, or usage data is included in update requests
- No cloud account is required; normal network metadata such as the request IP is visible to GitHub

✅ **User Control**  
- No update is installed without confirmation
- Users may ignore available updates
- Features can be disabled

✅ **Transparency**  
- The update-check schedule and GitHub requests are documented
- No hidden telemetry or user-data collection
- Other features use local APIs unless documented otherwise

✅ **No Surveillance**  
- No activity tracking
- No usage monitoring
- No behavioral profiling

---

## Recommendations

### Current Implementation: KEEP AS-IS
All 62 implemented features are privacy-respecting. No changes needed.

### Before Adding New Features
1. Audit any external APIs (especially cloud services)
2. Default to local-only operation
3. Make opt-in (not opt-out) for any analytics
4. Document all external communications
5. Never collect user behavior without explicit, informed consent

### Ongoing Monitoring
- Continue regular privacy audits
- Review dependencies for privacy policies
- Monitor for any added external communications
- Keep open-source and auditable

---

## Conclusion

**Titans Shell is fully compliant with privacy-first principles.**

All 62 implemented features respect user privacy. There are no invasive behaviors, no forced authentication, no mandatory tracking, and no external data collection. The implementation successfully positions Titans Shell as a privacy-respecting alternative for users leaving Windows due to surveillance concerns.

---

**Audit Conducted:** November 13, 2026  
**Auditor:** Privacy & Security Review  
**Next Review:** Upon addition of new external features
