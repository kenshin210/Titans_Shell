import threading
import time
from datetime import datetime, timedelta

from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import QLabel, QPushButton, QVBoxLayout

from Application.core import modules
from Application.core.time_sync import start_ntp_sync_thread
from Application.core.weather import fetch_current_weather
from Application.ui.Settings.DebugLogging import log_warning


class HomeInfo(QObject):
    """The clock and the weather on the Home screen, and the clock's time."""

    def __init__(self, shell):
        """Prepare for the given shell window; the clock starts with the PC's own time."""
        super().__init__(shell)
        self.shell = shell
        # (synchronised time, CLOCK_BOOTTIME reading) pair; see current_ntp_time.
        self._clock_reference = (datetime.now().astimezone(), time.clock_gettime(time.CLOCK_BOOTTIME))

    def create_home_info_layout(self):
        """Build the bottom-left column with the weather, clock and shell version labels."""
        flat_style = (
            "QPushButton {"
            "background: transparent; border: none; padding: 0px;"
            "color: #AAAAAA; font-size: 15px; font-weight: bold; text-align: left;"
            "}"
            "QPushButton:hover, QPushButton:focus { color: #FFFFFF; }"
        )
        self.shell.weather_label = QPushButton("Current weather\nSet a city and country in Settings > General > Weather")
        self.shell.weather_label.setObjectName("shellWeather")
        self.shell.weather_label.setFlat(True)
        self.shell.weather_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shell.weather_label.setStyleSheet(flat_style)
        self.shell.weather_label.clicked.connect(lambda: self.shell.show_settings_page("weather"))

        self.shell.clock_label = QPushButton("Loading Time...")
        self.shell.clock_label.setObjectName("shellClock")
        self.shell.clock_label.setFlat(True)
        self.shell.clock_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shell.clock_label.setStyleSheet(flat_style)
        self.shell.clock_label.clicked.connect(lambda: self.shell.show_settings_page("ntp"))

        self.shell.cast_label = QPushButton("Cast to: Titans Cast")
        self.shell.cast_label.setObjectName("shellCast")
        self.shell.cast_label.setFlat(True)
        self.shell.cast_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shell.cast_label.setStyleSheet(flat_style)
        self.shell.cast_label.clicked.connect(lambda: self.shell.show_settings_page("titans_cast"))
        self.shell.weather_label.setVisible(modules.is_active(self.shell.config, "weather"))
        self.shell.integrations.setup_titans_cast(startup=True)

        self.shell.version_label = QLabel()
        self.shell.version_label.setObjectName("shellVersion")
        self.shell.version_label.setStyleSheet(
            "background: transparent; color: #AAAAAA; font-size: 15px; font-weight: bold;"
        )
        self.shell.update_home_version()
        self.shell._shell_update_service.changed.connect(self.shell.update_home_version)

        layout = QVBoxLayout()
        layout.setSpacing(8)
        layout.addWidget(self.shell.weather_label)
        layout.addWidget(self.shell.clock_label)
        self.shell.clock_label.setVisible(modules.is_active(self.shell.config, "clock"))
        layout.addWidget(self.shell.cast_label)
        layout.addWidget(self.shell.version_label)
        return layout

    def update_clock_display(self):
        """Show the synchronised time formatted per the configured time format."""
        now = self.current_ntp_time
        country = self.shell.config.get("_ntp_country", "New Zealand")
        time_format = self.shell.config.get("_time_format", "12-Hour (AM/PM)")

        if time_format == "24-Hour":
            time_str = now.strftime("%H:%M:%S")
        else:
            time_str = now.strftime("%I:%M:%S %p")

        formatted_time = f"{now.strftime('%A, %d %B %Y')}  –  {time_str} ({country})"
        self.shell.clock_label.setText(formatted_time)

    def start_ntp_sync_thread(self):
        """Start the background thread that periodically synchronises the clock over NTP."""
        if not modules.is_active(self.shell.config, "time_sync"):
            return
        self.stop_ntp_sync_thread()
        self._ntp_stop_event = threading.Event()
        self._ntp_thread = start_ntp_sync_thread(
            self.shell.config,
            self._ntp_stop_event,
            lambda ntp_time, stopped=self._ntp_stop_event: (
                None if stopped.is_set() else self._update_ntp_time(ntp_time)
            ),
        )

    def stop_ntp_sync_thread(self):
        """Stop NTP syncing and go back to the system clock."""
        stop_event = getattr(self, "_ntp_stop_event", None)
        if stop_event is not None:
            stop_event.set()
            self._ntp_stop_event = None
        self._clock_reference = (datetime.now().astimezone(), time.clock_gettime(time.CLOCK_BOOTTIME))

    def _update_ntp_time(self, ntp_time):
        """Anchor the clock to a freshly synchronised NTP time (safe from any thread)."""
        self._clock_reference = (ntp_time, time.clock_gettime(time.CLOCK_BOOTTIME))

    @property
    def current_ntp_time(self):
        """Synchronised time now: the last NTP time plus boot-clock time elapsed since.

        CLOCK_BOOTTIME keeps counting while an app runs and through suspend, so the
        Home clock no longer freezes or drifts between NTP syncs.
        """
        reference, boot_seconds = self._clock_reference
        elapsed = time.clock_gettime(time.CLOCK_BOOTTIME) - boot_seconds
        return reference + timedelta(seconds=elapsed)

    def refresh_weather(self):
        """Fetch the weather for the configured location asynchronously and update the home label."""
        if not modules.is_active(self.shell.config, "weather"):
            return
        city = self.shell.config.get("_weather_city", "").strip()
        country = self.shell.config.get("_weather_country", "").strip()
        if not city and not country:
            self.shell.weather_label.setText(
                "Current weather\nSet a city and country in Settings > General > Weather"
            )
            return
        if not city or not country:
            self.shell.weather_label.setText("Current weather\nComplete your location in Settings > General > Weather")
            return

        temperature_unit = self.shell.config.get("_weather_temperature_unit", "Celsius")
        self.shell.weather_label.setText(f"Current weather\nLoading {city}, {country}...")

        def update_weather(result):
            """Show the fetched weather on the home label, or a failure note."""
            if isinstance(result, Exception):
                log_warning(f"Weather lookup failed for {city}, {country}.", details=str(result))
                self.shell.weather_label.setText(f"Current weather unavailable\n{city}, {country}")
                return

            feels_like = (
                f" · Feels like {result['feels_like']}{result['unit']}"
                if result["feels_like"] is not None else ""
            )
            self.shell.weather_label.setText(
                f"{result['icon']} {result['temperature']}{result['unit']} · "
                f"{result['description']}{feels_like}\n"
                f"{result['city']}, {result['country']}"
            )

        self.shell.run_async(
            lambda: fetch_current_weather(city, country, temperature_unit),
            update_weather,
        )
