# Titans Shell

**Current version:** see [`VERSION`](./VERSION).

Titans Shell is a console-style Linux shell built with PyQt6. Its main
window is borderless and automatically opens in true fullscreen mode.
It gives games, desktop apps, streaming services, and website shortcuts
a shared home screen that is comfortable to use from a couch with a gamepad.

It is still alpha software. The automated setup and package-management features
target **Arch Linux with pacman**. Other Linux distributions need manual setup,
and Windows and macOS are not supported. Starting the shell on either
platform exits with a Linux requirement message before the splash screen opens.

## What Titans can do

- Launch desktop programs and website shortcuts from a customizable Home screen.
- Organize Home shortcuts into profiles and change their order or visibility.
- Automatically split Home shortcuts into pages. Configure the page size,
  animation and duration under **Settings > Home Screen**; disable paging there
  to keep all shortcuts on one screen. Moving past the first or last tile
  switches pages and wraps around.
- Track launched applications from the **Running Apps** view.
- Navigate the shell with an SDL-compatible controller.
- Control Firefox website shortcuts with a built-in controller bridge.
- Open an on-screen keyboard for use inside and outside Titans.
- Show weather, Wi-Fi status, and a selected Bluetooth controller or device
  battery on the Home screen.
- Show the installed shell version below the Home screen date and time.
- Show the signed-in Linux account name at the top of the Home screen.
- Configure an optional idle screensaver under **Settings > Display & Sound > Screensaver**.
  Add local images, GIFs or videos and choose the idle and rotation intervals.
  Keyboard, mouse or controller input dismisses it; it runs only while Titans is active.
- **Advanced Menu > Modules** turns optional features on or off, each on its
  own: Control Centre and its controller button, Quick Settings, performance
  display, FPS counter, Notification Inbox, video background, weather, clock,
  controller battery, Titans Cast, screensaver, navigation sounds, controller
  support, app cursor, on-screen keyboard, global keyboard shortcuts, internet
  time sync, update checks, Jellyfin audio, Bluetooth, KDE Connect, screen
  recorder, Task Manager and the Applications tabs. A module whose Python package, program or
  hardware is missing (for example OpenCV, pygame-ce, python-evdev,
  `bluetoothctl`, or a Bluetooth adapter) is skipped automatically and Titans
  keeps running without it; its settings page explains what is missing.
  Controller support and global shortcuts apply after restarting Titans; the
  others apply immediately.
- **Titans Cast** makes this PC show up as a Cast receiver, and sets itself up:
  when Titans starts and finds no working receiver, it downloads
  [Titans Cast Receiver](https://github.com/kenshin210/Titans-Cast-Reciever) and
  Google's Open Screen, builds them in the background in
  `~/.local/share/titans-shell/titans-cast-receiver` and starts the receiver when
  it is ready (Arch Linux, x86_64, about 7.5 GB; 5 to 30 minutes, once). The Home
  screen shows the progress, an interrupted download carries on where it stopped,
  and a failed one is tried again. The same happens when a system update stops the
  receiver from working.
  - The packages it needs are installed by `ArchModuleInstall.sh`. If one is
    missing later, Titans installs it by itself.
  - Nothing is downloaded by itself on a metered connection.
  - To turn this off, untick **Download, build and repair the receiver
    automatically** in **Settings > Applications > Titans Cast**, or cancel the
    download there. The button on that page does the same by hand and gets newer
    versions; those are never installed without asking.
- The receiver name (for example "Cast to: Titans Cast") and its state are shown on
  the Home screen under the clock, so you know what to pick in the Cast list. The
  page can rename the receiver, stop it from starting with Titans, or hide the Home
  screen line. A receiver of your own is used before the downloaded one:
  `titans-cast-receiver` on `PATH`, then
  `~/Desktop/Titans-Cast-Reciever/build/titans-cast-receiver`, or a path you set on
  the page. A source folder in which Open Screen was never built is skipped.
  A receiver already running (for example its systemd service) is detected and
  not started twice. A receiver Titans started stops when Titans closes, and is started
  again when it ends by itself, for example because the network was not connected yet.
- **Settings > KDE Connect** pairs phones and other PCs on the same network.
  Pairing requests from a phone are shown on screen with their key. A paired
  phone can control this PC with the KDE Connect app; the page can ring it, ping
  it, send it a file or the clipboard, and shows its battery level. It needs the
  `kdeconnect` package, which `ArchModuleInstall.sh` installs and the page can
  install too. If the firewall of this PC (firewalld or ufw) keeps phones out,
  the page says so and **Allow in Firewall** opens it after you confirm.
- **Advanced Settings > Users** can create a standard Linux user through
  AccountsService. Administrator authorization and a password are required.
  If password setup fails after creation, use system account settings to finish
  or remove the account.
- **Settings > Network > Wi-Fi > Set Up with Phone** starts a temporary WPA2
  hotspot after confirmation. Scan the first QR to join it, then scan the
  second to open the setup page and enter the target Wi-Fi details. Setup
  expires after five minutes and may interrupt the selected adapter's current
  connection. The page uses HTTP over the hotspot: only share its hotspot and
  page codes with trusted people. Other internet connections may be shared with
  hotspot clients. NetworkManager, `dnsmasq`, and a WPA2 access-point-capable
  Wi-Fi adapter are required.
- Select the Home screen's **⚙ Settings** button to open **Quick Settings**:
  keycards for Updates, Bluetooth, Accessibility, Account & Profiles, and
  Screen Record, plus an **All Settings** card that opens the full Basic or
  Advanced menu.
- Record the screen with sound from Quick Settings or the Control Centre. The
  recording continues while you use other apps; press the card again to stop. Files are saved in
  **Videos > Titans Recordings**. Recording stops by itself when less than
  1 GB of disk space is left. It uses `gpu-screen-recorder`.
- Press the Xbox button to open a Control Centre over the Home screen or the app
  that is running: Wi-Fi, Bluetooth, volume, brightness, screen recording and
  the performance display.
- Show FPS, processor, graphics card, memory and temperatures on screen, also
  over fullscreen games. See [Performance display](#performance-display).
- Read the notifications KDE showed in **Advanced Menu > Notification Inbox**.
  They are collected while Titans runs, and KDE keeps showing them as usual. The
  inbox keeps the latest 200 on this PC only.
- Manage Wi-Fi, Bluetooth, sound, displays, VPN connections, and proxy settings.
- Use basic or advanced settings, including themes, backgrounds, button styles,
  startup screens, navigation sounds, display profiles, accessibility options,
  notifications, users and sessions, storage, and logging.
- Show CPU, memory, network, and available temperature information in Task
  Manager.
- Check for system and shell updates, verify shell files, and inspect
  package integrity.

The optional **Applications** module uses pacman to search for, install, and
remove applications from the Arch repositories. It is disabled by default.

## Requirements

The supported automated installation is for:

- Arch Linux with `pacman`
- A normal desktop user with sudo access
- An active graphical desktop session
- Network access
- Enough disk space for system packages and a local Python environment

The installer does not install a desktop environment or display manager, and it
does not enable NetworkManager, Bluetooth, or display-manager services.

Controller input, brightness, audio, networking, global shortcuts, and window
switching depend on the user's hardware, desktop session, available services,
and device permissions. Some features may show as unavailable when the required
tool or service is not present.

## Install on Arch Linux

### Recommended: graphical setup

Clone the project into a folder owned by your desktop user:

```sh
git clone https://github.com/kenshin210/Titans_Shell.git
cd Titans_Shell
```

Run the installer:

```sh
bash ArchModuleInstall.sh --gui
```

If Zenity is not installed, run this command in a terminal to select an option
from the terminal menu. The dependency installation installs Zenity for later
graphical setup. Autostart always asks separately.

For a normal first install, choose **Shell dependencies only**. That installs
the system tools and Python packages without adding desktop autostart.

The installer also:

- Creates `.venv` in the project folder.
- Verifies the shell's Python modules can be imported after installation.
- Installs Firefox, AntiMicroX, NetworkManager tools, audio/display helpers, and
  other runtime dependencies.
- Installs KDE Connect and, if the firewall of this PC blocks it, asks whether to
  allow it.
- Installs the Titans admin helper, see [Administrator rights](#administrator-rights).
- Loads the Linux `uinput` module.
- Gives the active local desktop user controlled access to `uinput` and keyboard
  event devices so the shell can provide controller-based and virtual input.

Restart Titans after installation. You may need to sign out and back in before
new input-device permissions take effect.

Do not run Titans itself as root.

When upgrading an older Launcher ZIP installation, download and extract the
complete Shell release to a user-owned folder instead of using the old built-in
updater. The old updater cannot install the renamed Shell files. Existing user
settings are retained separately in your home directory.

### Command-line setup

```sh
bash ArchModuleInstall.sh --shell
```

This installs shell dependencies only. The default mode also does the same
thing when no graphical session is detected.

After installation, start Titans with:

```sh
.venv/bin/python shell.py
```

Or double-click **Titans-Shell.desktop** (shown as *Titans Shell*) in the Titans
folder. The first time, your file manager may ask whether to trust or continue;
accept it. For an icon on the desktop, drag the file there and choose **Link
Here**. Moving or copying it does not work, because it starts the Titans in its
own folder.

If phone Wi-Fi setup reports missing Python packages after updating an existing
installation, rerun the shell dependency installer, then start with the
virtual environment command above. To install just those packages into an
existing shell virtual environment, run:

```sh
.venv/bin/python -m pip install qrcode dbus-next
```

If the kernel was updated while `uinput` was unavailable, reboot into the new
kernel and rerun the installer.

### Manual setup on other Linux distributions

There is no supported installer for Debian, Ubuntu, Fedora, or another
distribution. A manual installation needs these Python packages in an isolated
environment:

```text
PyQt6
opencv-python
pygame-ce
psutil
evdev
dbus-next
qrcode
```

Equivalent system packages from
[`ArchModuleInstall.sh`](./ArchModuleInstall.sh) must be installed and
configured separately. Pacman-based app installation, removal, system updates,
and package repair are Arch-specific and will not work without a suitable Arch
setup.

## Optional autostart

If Titans should start when the desktop user signs in, run:

```sh
bash SetupAutostart.sh --gui
```

This creates an XDG autostart entry for the current checkout. It does not enable
automatic login. Move the checkout? Rerun the script so the entry points to the
new location. Existing Titans Launcher autostart entries continue to work via
a compatibility entry point; rerun the script to replace the old entry if desired.

Autostart needs no administrator rights. To remove it, delete
`~/.config/autostart/titans-shell.desktop` (older installs used
`titans-launcher.desktop`).

## Administrator rights

Titans runs as your normal user. The few jobs that need administrator rights go
through one small program owned by root, `/usr/lib/titans-shell/titans-helper`.
Installing it asks for the administrator password once; after that Titans does
these jobs without asking for it again:

- update the whole system, and check the installed packages
- install, remove or repair packages by name
- see whether the firewall blocks KDE Connect, and open its ports
- change the name of the PC

It refuses everything else. It takes package names from the enabled repositories
only (no files, web addresses or pacman options), and it never removes packages
the system needs. Titans still asks you to confirm before it changes anything.

This works only for the user signed in at the PC itself, not over SSH. **Every
program running as that user can start the same jobs**, not only Titans. To be
asked for a password every few minutes instead, replace `yes` by
`auth_admin_keep` in `/usr/share/polkit-1/actions/org.titans.shell.policy`, which
[comes from here](./packaging/admin/org.titans.shell.policy). Installing the
helper again puts the original back.

Creating user accounts, mounting internal drives and some network and VPN
changes are not part of the helper. Those system services may still ask. The
on-screen keyboard or a phone can then type the password, see
[On-screen keyboard](#on-screen-keyboard).

`ArchModuleInstall.sh` installs the helper together with the packages. After an
update from version 0.54 or older, or when Titans says the helper is missing or
too old, run this once in the Titans folder:

```sh
bash ArchModuleInstall.sh --helper
```

To remove the helper (Titans keeps working, without the jobs above):

```sh
bash ArchModuleInstall.sh --uninstall-helper
```

**Upgrading from an older version:** earlier autostart setups could allow pacman
without a password for everything running as your user. That is unsafe, because
pacman can be used to become root. Titans no longer needs it, and both installers
offer to remove `/etc/sudoers.d/titans-pacman-USERNAME` when it is there.

## Optional Jellyfin HDMI audio passthrough

For an HTPC connected to an AV receiver, this sets up Jellyfin Desktop to send
Dolby and DTS audio (AC3, E-AC3, DTS, DTS-HD MA, TrueHD, including Atmos and
DTS:X) to the receiver untouched:

```sh
bash JellyfinPassthrough.sh --gui
```

The same actions are in the shell under **Settings > Advanced Menu >
Applications > Jellyfin Audio**: check the setup, preview the changes, apply
them after confirming, or undo the last one.

It reads what the receiver reports it supports. It changes only per-user
files: the Jellyfin Desktop audio settings and one WirePlumber rule. Each
file is backed up first, and every step asks before it runs. PipeWire stays
in place. Use `--check` or `--dry-run` to see what it would do, and
`--rollback` to undo it. The full guide, with testing and troubleshooting,
is [documents/JELLYFIN_PASSTHROUGH.md](documents/JELLYFIN_PASSTHROUGH.md).

## Everyday controls

The controller bindings can be changed under **Settings > Controller**. The
default Xbox-style layout uses:

| Input | Action |
| --- | --- |
| D-pad or left stick | Move between controls |
| A | Select |
| B | Back or cancel |
| LB / RB | Previous / next tab |

The Home screen, settings menus, dialogs, task manager, app views, and Control
Centre are designed around that navigation.

### Firefox shortcuts

To add uBlock Origin on Arch Linux, open **Settings > General > Browser** and
select **Install uBlock Origin**. After confirmation and administrator
authentication, Titans installs the `firefox-ublock-origin` package for the
system Firefox installation, including use outside Titans. Restart Firefox and
approve or enable the add-on if prompted. The package can be removed with
pacman; Firefox policies or other Firefox installations may affect availability.
No extension is installed automatically at shell startup.

For Firefox website shortcuts using Titans' built-in controller bridge:

| Input | Action |
| --- | --- |
| D-pad / left stick | Navigate the page |
| A | Select the focused item |
| B | Browser Back |
| Left / right shoulders | Change focus direction |
| Right stick | Move the pointer |
| Right trigger | Hold left click |
| Left trigger | Hold right click |

This mode requires an SDL-recognized controller, `pygame-ce`, `evdev`, and
`uinput` access. A configured AntiMicroX profile is used for non-Firefox
shortcuts. Stop an independently running AntiMicroX instance when using the
built-in Firefox bridge to avoid conflicting input.

When **Controller can close this app** is enabled for a shortcut in the
application editor, holding Back (B) for 1.2 seconds closes that application
and returns to Titans. Titans signals the app's whole process group, so helper
processes it started also close. With the option off, the controller never
closes the app. The Xbox button does not close apps, however long it is held.
**Settings > Controller** can switch holding Back off, change its time, or give
**Close the running app** a button of its own.

An AntiMicroX profile that Titans starts for a shortcut is stopped when that
application exits.

### Controller settings

**Settings > Controller** changes what every button does and shows the default
next to it. Changes are saved and work straight away.

- **Change** replaces the buttons of a row, **Add** gives it one more, **Default**
  puts the original back and **Clear** leaves it without a button.
- A button does one thing. When it is given to another row, the first row loses
  it. Moving, Select and Back always keep a button, so the controller cannot be
  locked out; changing Select to B, for example, makes Back A.
- The keyboard is opened by two buttons: hold the first and press the second.
- Below that are the Control Centre button, how far and how fast the stick moves,
  holding Back, and the speed, dead zone and click trigger of the cursor in apps.
- **New Profile** keeps another set of buttons. The profile that is selected is
  the one in use.

### On-screen keyboard

- Hold the controller Guide/Xbox button and press B to open the keyboard. When it
  is open already, for example behind an app, it is opened again on top and keeps
  what was typed.
- Press **Ctrl+Alt+K** for the keyboard shortcut while Titans is running. Pressing
  it again closes the keyboard.
- D-pad or left stick moves between keys.
- A selects, X or LB deletes, and RB inserts a space.
- B cancels or closes the keyboard.

**Passwords.** On KDE, when a program asks for a password (administrator rights,
KWallet, SSH, GnuPG or a network) while Titans or an app started from it is in
use, the keyboard opens below that window by itself. **OK** confirms the password
and leaves the keyboard open in case it was wrong; B cancels both. If you closed
the keyboard, press Xbox + B to get it back. What you type goes only to the
password window while that is in front, and is not kept or logged. **Settings >
Controller > Passwords** turns the automatic opening off.

A phone paired in KDE Connect can type the password too: open KDE Connect on the
phone, then **Remote input**, and use its keyboard. On Wayland, KDE asks once on
the PC whether the phone may control it, so try this once before you need it.

The lock screen and the login screen belong to KDE; no program can put a keyboard
over them.

External typing requires `evdev`, access to keyboard event devices, and write
access to `uinput`. The installer configures these permissions for a local
desktop session. A US keyboard layout is expected.

### Quick Settings

The Home screen's **⚙ Settings** button opens Quick Settings. Move between
cards with the D-pad or left stick, press A to open one, and B or Esc to close.

| Card | Opens |
| --- | --- |
| All Settings (top right) | The full settings menu, in the Basic or Advanced mode used last |
| Updates | **About Device > System Update** |
| Bluetooth | **Bluetooth** |
| Accessibility | **General > Accessibility** |
| Account & Profiles | **Advanced Settings > Users** (Users & Sessions) |
| Screen Record | Starts or stops a recording |

Menu paths elsewhere in this document, such as **Settings > General > Browser**,
are inside All Settings. Selecting the Home clock or weather still opens their
settings directly.

### Control Centre

Press the **Xbox (Guide) button** briefly to open the Control Centre, also over a
running app. When it is open already, a new one replaces it; B or Esc closes it.
Holding the button does nothing. When something else needs that button, hold **View + Menu**
together instead; a pop-up tells you when this changes. That happens when:

- Steam is running, or another program such as Moonlight or AntiMicroX is reading
  the controller;
- you gave the Xbox button to **Close the running app**, and the open app allows that;
- your controller profile uses the Xbox button for something else.

While the menu is open over an app that reads the controller itself, the
controller only moves the menu, not the game.

**Settings > General > Overlays** chooses the controller button, the keyboard
shortcut, and the size, position, card opacity and darkening of the Control
Centre and of Quick Settings, with a preview of each.

The default **Ctrl+Shift+Space** shortcut opens the Control Centre too, including
while another application is active. When input-device access is unavailable, it remains usable from the Titans
window but cannot be captured globally.

The Control Centre exposes only controls detected on the current system. Wi-Fi,
Bluetooth, volume, and brightness can appear as unavailable if the required
backend is missing.

### Performance display

Turn on **Performance** in the Control Centre to see how the PC is doing in a
corner of the screen, also over fullscreen apps. **Settings > Applications >
Performance** chooses the figures (FPS and frame time, graphics card, graphics
memory, processor, memory, temperatures, network and clock), the corner, layout,
size, background and how often it updates.

FPS is counted by [MangoHud](https://github.com/flightlessmango/MangoHud) (the
`mangohud` package) inside apps started from Titans, except web browsers. If an
app does not start with it, turn off **FPS Counter** in Modules.

### Advanced terminal

Under **Advanced Settings > Logging > Terminal**, use **New Terminal** to clear
the output and stop the current command before running another. Each command
already runs in a separate shell, so working-directory and environment changes
do not persist between commands. Commands time out after 15 seconds. Processes
that deliberately detach from the command's session may continue running. Use
**Text Color** to choose a saved color for the terminal text. Press Up and Down
in the command input to browse previous commands. History is kept in memory
across new terminals and settings pages until Titans closes; terminal commands
are also recorded in the application logs.

## Applications and Home profiles

In **Settings > Applications**, switch to the Advanced Menu to edit a shortcut.
For a **Website**, the **Display mode** dropdown saves a choice for that site:

- **Normal window**: launch without kiosk or maximized startup flags.
- **Maximized window**: use Firefox's maximized startup option.
- **Fullscreen (KDE Wayland)**: ask KWin to fullscreen the launched Firefox
  window without enabling kiosk restrictions.
- **Kiosk**: use Firefox's kiosk mode.

Existing website shortcuts keep kiosk mode unless changed. Maximized and
Fullscreen modes require Firefox; automatic Fullscreen also requires a KDE
Wayland session with working KWin scripting and `qdbus`. If the fullscreen
request fails, Titans reports the error instead of treating it as successful.
Changing a website's mode takes effect the next time it is launched. These
choices do not change Titans' own fullscreen window or guarantee that
an external keyboard overlay will retain focus.

Titans keeps a single lifecycle manager for Home shortcuts and the Running Apps
view. A command is split into an executable and arguments, not passed through a
shell. Shell operators, substitutions, and pipelines are therefore not
interpreted.

The manager tracks the child process Titans started. It does not track detached
processes or apps that hand their work to an existing process. Successful exits
are shown as stopped; unexpected non-zero exits and signals are shown as crashes.
Titans does not automatically restart crashed apps.

Application shortcuts, running state, and crash information are stored under
`~/.local/share/titans/`.

## Appearance, accessibility, and profiles

In Advanced Settings, use the arrows at the right of the General tabs to scroll
through tabs that do not fit on screen. Partially covered tabs are hidden until
they can be selected; at very narrow widths, one tab is shortened to fit.

### Home layout

**Settings > Home Screen > Layout** arranges the apps on Home as a single
**Row**, as a **Grid** with several rows, or as a **Carousel** with the selected
app large in the middle. The grid makes its tiles a little smaller on low
screens and never puts more apps on a page than fit. All three work with
controller, keyboard and mouse.

### Share a theme

**Settings > General > Share Theme** saves the look of Titans as one
`.titanstheme` file in `Documents/Titans Themes`: accent and keyboard colors,
tile style, background video, navigation sound and keyboard picture. Your apps,
accounts and folder names are not in it. Leave out the media files if you may
not pass them on.

**Import Theme** checks a file, says what it changes and asks first. Values Titans
does not offer itself, and media that are not what their name says, are refused.
**Undo Last Import** brings the look from before back. Imported media are kept in
`~/.local/share/titans-shell/themes`. A video, sound or picture from somebody you
do not trust can still be harmful, as with any such file.

### Other settings

Settings lets you change the:

- Background video and startup screen.
- Theme, accent color, corner style, and button treatment.
- Navigation sound and volume.
- Animation and motion-reduction preferences.
- Text size, high contrast, and focus indicators.
- Keyboard colors, background image, and opacity.
- Home shortcut profiles.
- Display profiles and audio preferences.

Startup images can be local images or GIFs. Changes to the startup screen take
effect the next time Titans starts. With animations disabled or Reduce Motion
enabled, animated images remain on their first frame.

Weather requires a city and country to be configured under
**Settings > General > Weather**.

## System and shell updates

Shell updates reject sources missing essential Shell entry, configuration, or
stylesheet files. A Launcher-era branch must be updated before it can provide
Shell updates.

Open **Settings > About Device > System Update** to manage both Arch system
updates and shell updates.

System updates remain active while Titans is open, even if you navigate away or
launch another application. The shell stays locked open until the operation
finishes. Check the update status before powering off the device, and back up
important files before major package work.

Shell updates:

- Check the public **Stable** or **Beta** branch.
- Support a trusted public **Custom** repository and branch.
- Run an initial background check after startup and then every six hours.
- Check for missing dependencies at the same time, using the package lists in
  `ArchModuleInstall.sh`. A notification names anything missing, and
  **Install Missing Packages** installs it after you confirm.
- After installing a shell update, check the new version's package list, offer to
  install what is missing, and check again that it was installed.
- Require confirmation before downloading or installing an update.
- Treat a source with an older `VERSION` as up to date; changes at the same
  version can still be installed.
- Bring the whole Titans folder in line with the selected source: changed files
  are replaced, new files and folders are added, and files deleted from the
  source are removed, including documents. The `.venv` folder, personal
  settings and controller profiles you changed are kept.
- Stop when a shell file was edited on this PC, rather than overwriting it.
  Python files you added inside `Application` are removed; the confirmation
  names what an update removes.
- Refuse dirty Git checkouts rather than overwriting local changes.
- Ask for a restart when changed code requires it.

## Debug codes

The DebugLogging module is implemented in
[`Application/ui/Settings/DebugLogging.py`](./Application/ui/Settings/DebugLogging.py).

If a settings module fails or is removed, the settings page shows a
`SETTINGS-XXXXXXXXXX` code. Search that code in
`~/.config/Titans-shell/application.log`, then use
[`DEBUG_CODES.md`](documents/DEBUG_CODES.md) to map the module label to its source file
and troubleshooting steps. Wayland virtual-input errors use
`WAYLAND-UINPUT-001`.

Installing a custom shell version runs code from that source as your user, so
only use repositories and branches you trust. Private repositories are not
supported.

The installed version is read from the root
[`VERSION`](./VERSION) file. For a release, change that file and regenerate the
file manifest:

```sh
.venv/bin/python generate_shell_manifest.py
```

## File checks and package repair

**Settings > About Device > File Check** can:

- Compare shell files with the bundled SHA-256 manifest.
- Check the bundled Python files for syntax errors.
- Use `pacman -Qkk` to inspect installed packages.

The result depends on installed package metadata and can report expected
configuration changes as differences. Unmanaged files are not checked, and the
bundled manifest is not independently authenticated.

After a package check, **Repair All Packages** can reinstall installed Arch
packages with a full upgrade. This is a significant system operation: it may
download a large amount of data, replace system files, and run package scripts.
Review the report, resolve package configuration prompts, and back up important
data first.

## Where Titans stores data

User settings:

```text
~/.config/Titans-shell/profiles.json
```

If the Shell profile is absent, existing Launcher settings are read from
`~/.config/Titans-launcher/profiles.json`; saving writes the Shell profile.
Notification preferences similarly fall back to `Titans-launcher/notifications.json`
under `XDG_CONFIG_HOME` (or `~/.config` by default).

Application state and crash details:

```text
~/.local/share/titans/apps
~/.local/share/titans/logs
```

Settings are written beside the existing file to a temporary file, synced, and
atomically replaced. If writing fails, the error is logged and the previous
settings file is retained. If the settings file cannot be read at startup, it
is renamed to `profiles.json.invalid-<number>` beside the original and Titans
starts with default settings, so the damaged file is kept for recovery.

Titans does not include usage telemetry. Internet-enabled features can still
contact external services for weather, time, and GitHub update metadata. See the
[privacy audit](documents/PRIVACY_AUDIT.md) for the current network and permission
behavior.

## Known platform boundaries

- Window activation uses `wmctrl` for X11/XWayland. KWin Wayland is also
  supported through its scripting interface; other Wayland compositors do not
  provide a generic equivalent.
- Hardware readings depend on what the Linux system exposes.
- Bluetooth battery information depends on Linux or BlueZ reporting it.
- Session switching depends on logind and a supported display-manager greeter.
- Titans does not install services, change global display-manager files, or
  configure a desktop session automatically. Creating a standard user requires
  administrator authorization.
- System power actions are explicit and require confirmation. Titans does not
  change power profiles, suspend automatically, or hibernate automatically.
- There is no achievement system, screenshot library, voice assistant, activity
  feed, or automated recommendation system.

## Use of AI

AI tools, including Claude, are used in the development of Titans Shell. They
help with testing, finding and fixing bugs, writing and reviewing code, and
documentation. Automated tests cannot cover every TV, controller or PC, so
please report anything that does not work on
[GitHub](https://github.com/kenshin210/Titans_Shell/issues).

## License

Titans Shell is Copyright (C) 2026 kenshin210. It is free software, licensed
under the [GNU General Public License](LICENSE), version 3 or (at your option)
any later version (`GPL-3.0-or-later`). You may use, share and change it; if you
distribute it or a changed version, you must do so under the same license and
make the source code available. It comes with no warranty.

This covers Titans Shell itself. Programs and libraries it uses have their own
licenses. The app icons and where they come from are listed in
[`Assets/Icons/CREDITS.md`](./Assets/Icons/CREDITS.md). YouTube and Google TV are trademarks of
Google LLC; Titans uses its own drawings for them, not their logos, and is not
made or approved by Google.
