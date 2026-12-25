# Titans Shell Debug Codes

Debug reports are managed by
[`Application/ui/Settings/DebugLogging.py`](../Application/ui/Settings/DebugLogging.py).

Use this document when an error, settings fallback, or Wayland input popup
displays a debug code.

## How to find a generated settings issue

1. Copy the complete code, for example `SETTINGS-91F5B2018A`.
2. Open `~/.config/Titans-shell/application.log`.
3. Search for the complete code.
4. The adjacent traceback identifies the exact settings module and source line.

Individual reports are also written under:

```text
~/.config/Titans-shell/debug-codes/<CODE>.txt
```

The report and `application.log` are in the same parent logging folder.

The first 10 characters after `SETTINGS-` are generated from the module label,
exception type, exception text, and traceback. They are intended for support
correlation; they are not a fixed module identifier. Module labels in the log
are also listed below.

## Unhandled exceptions (`CRASH-` codes)

If an exception reaches the shell's Python exception hook, it records a
`CRASH-` code followed by 10 hexadecimal characters. No popup is required.
Look in `application.log` or the matching `debug-codes/<CODE>.txt` report for
the exception and traceback. A forced process termination or native crash may
not reach the hook.

## Settings module locations

| Module label | Likely source |
| --- | --- |
| `general`, `background`, `theme`, `buttons`, `power`, `ntp`, `weather` | `Application/ui/Settings/Settings_Basic.py` or `Application/ui/Settings/Settings_Advanced.py` |
| `kde_connect` | `Application/ui/Settings/KdeConnectSettings.py`, `Application/core/kde_connect.py` and `Application/core/firewall.py` |
| `modules` | `Application/ui/Settings/ModulesSettings.py` and `Application/core/modules.py` |
| `titans_cast` | `Application/ui/Settings/TitansCastSettings.py` and `Application/core/titans_cast.py` |
| `screensaver` | `Application/ui/Settings/ScreensaverSettings.py` |
| `startup` | `Application/ui/Settings/StartupScreenSettings.py` |
| `browser` | `Application/ui/Settings/BrowserSettingsWidget.py` |
| `accessibility` | `Application/ui/Settings/AccessibilitySettingsWidget.py` |
| `sound_display` | `Application/ui/Settings/SoundDisplaySettings.py` |
| `network`, `network_wifi`, `network_vpn`, `network_proxy`, `network_details` | `Application/ui/Settings/NetworkSettings.py` and `Application/ui/Settings/WifiSettings.py`, `VpnSettings.py`, `ProxySettingsTab` |
| `bluetooth` | `Application/ui/Settings/BluetoothSettings.py` |
| `controller` | `Application/ui/Settings/ControllerSettings.py` |
| `applications`, `app_icons`, `uninstall_apps`, `applications_module` | `Application/ui/Settings/Settings_Advanced.py` and `Application/ui/InstallApps.py` |
| `overlays` | `Application/ui/Settings/OverlaySettings.py`, `Application/ui/widgets/overlay_layout.py` and `Application/core/overlay_button.py` |
| `performance` | `Application/ui/Settings/PerformanceSettings.py`, `Application/core/performance.py` and `Application/osd.py` |
| `jellyfin_audio` | `Application/ui/Settings/JellyfinPassthroughSettings.py` and `Application/core/jellyfin_passthrough.py` |
| `home_profiles` | `Application/ui/Settings/HomeProfilesWidget.py` |
| `task_overview`, `task_applications` | `Application/ui/Settings/TaskManager/Overview.py` and `ApplicationsTab.py` |
| `users`, `users_sessions`, `notifications` | `Application/ui/Settings/UserNotificationStorageSettings.py` |
| `notification_inbox` | `Application/ui/Settings/NotificationInboxWidget.py` |
| `logging` | `Application/ui/Settings/Settings_Advanced.py` |
| `about_device`, `about_system_update`, `about_file_check`, `about_storage` | `Application/ui/Settings/About Device/AboutDeviceSettings.py`, `Updates.py`, `FileCheck.py`, and `UserNotificationStorageSettings.py` |
| `Settings panel`, `Basic settings`, `Advanced settings` | `Application/shell.py` |

## Static debug codes

### `WAYLAND-UINPUT-001`

**Area:** External controller input or virtual on-screen keyboard.

**Source:** `Application/core/browser_controller.py` and
`Application/ui/keyboard_manager.py`.

**Meaning:** The shell's virtual input failed during a Wayland session.
This code does not diagnose Steam or KDE input forwarding.

**Resolution:**

- Verify that the shell's Python environment has `evdev` installed.
- Verify `/dev/uinput` exists and that the shell user can write to it.
- Check `~/.config/Titans-shell/application.log` for the original exception.

No Wayland session change is required. Allowing legacy X11 apps to read all
keys does not grant access to `/dev/uinput`.

## Diagnosing removed or broken modules

A missing module should first appear as an `ImportError`, `AttributeError`,
or missing file entry in the application log. Then inspect:

1. The module label shown in the settings fallback.
2. The source file listed in the table above.
3. The traceback after the debug code in `application.log`.
4. `shell-files.sha256.json` to confirm the distributed file is present.

Do not delete or reset `application.log`; retain it when reporting a bug.
