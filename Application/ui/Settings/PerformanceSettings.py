"""Applications > Performance: choose what the on-screen performance display shows."""

from PyQt6.QtWidgets import QCheckBox, QGridLayout

from Application.core import modules, performance
from Application.ui.Settings.ModulesSettings import PackageInstallButton
from Application.ui.Settings.OverlaySettings import SavingPage, add_choice, add_slider


class PerformanceSettingsWidget(SavingPage):
    """Settings of the performance display; every change is visible at once."""

    def __init__(self, shell):
        """Build the switch, the figures to show and the look."""
        super().__init__(
            shell, "Performance",
            "Shows how the PC is doing in a corner of the screen, also over games and other "
            "fullscreen apps. You can also turn it on and off in the Control Centre.",
        )
        self.display = performance.display_for(shell)
        options = performance.clean_options(shell.config)

        self.switch = QCheckBox("Show the performance display")
        self.switch.setChecked(self.display.visible)
        self.switch.clicked.connect(self.display.set_visible)
        self.display.changed.connect(self._show_state)
        self.content.addWidget(self.switch)

        self.add_section("Figures")
        grid = QGridLayout()
        grid.setHorizontalSpacing(40)
        self.metric_boxes = {}
        for index, (key, label) in enumerate(performance.METRICS.items()):
            box = QCheckBox(label)
            box.setChecked(key in options["metrics"])
            box.clicked.connect(self._save_metrics)
            grid.addWidget(box, index // 3, index % 3)
            self.metric_boxes[key] = box
        grid.setColumnStretch(3, 1)
        self.content.addLayout(grid)

        form = self.add_section("Look")
        add_choice(form, "Position", [(name, name) for name in performance.POSITIONS], options["position"],
                   lambda value: self._set("_performance_position", value))
        add_choice(form, "Layout", [(name, name) for name in performance.LAYOUTS], options["layout"],
                   lambda value: self._set("_performance_layout", value))
        add_slider(form, "Size", options["size"], performance.SIZE_RANGE, 10,
                   lambda value: self._set("_performance_size", value))
        add_slider(form, "Background opacity", options["opacity"], performance.OPACITY_RANGE, 5,
                   lambda value: self._set("_performance_opacity", value))
        add_choice(form, "Update every", [("Half a second", 500), ("Second", 1000), ("2 seconds", 2000)],
                   options["interval"], lambda value: self._set("_performance_interval", value))

        self.add_section("FPS")
        self.add_hint(
            "FPS is counted by MangoHud inside apps started from Titans, not in web browsers. If an "
            "app does not start with it, turn off the FPS Counter module."
        )
        self.fps_box = QCheckBox("Count FPS in apps started from Titans")
        self.fps_box.setChecked(modules.is_enabled(shell.config, "fps_counter"))
        self.fps_box.clicked.connect(self._set_fps)
        self.content.addWidget(self.fps_box)
        self.fps_status = self.add_hint("")
        if modules.missing_requirements("fps_counter"):
            self.content.addWidget(PackageInstallButton(
                shell, modules.get("fps_counter"), self.fps_status, section="performance",
            ))
        self._show_fps_status()
        self.content.addStretch()

    def _show_state(self):
        """Follow the display when it is switched elsewhere."""
        self.switch.setChecked(self.display.visible)

    def _set(self, key, value):
        """Keep a setting and show it straight away."""
        self.save(key, value)
        self.display.apply()

    def _save_metrics(self):
        """Keep the ticked figures."""
        self._set("_performance_metrics", [key for key, box in self.metric_boxes.items() if box.isChecked()])

    def _set_fps(self, enabled):
        """Turn the FPS Counter module on or off."""
        modules.set_enabled(self.shell.config, "fps_counter", enabled)
        self.shell.save_config_file()
        self.shell.apply_module("fps_counter")
        self._show_fps_status()

    def _show_fps_status(self):
        """Say whether FPS can be counted."""
        text = modules.status_text(self.shell.config, "fps_counter")
        self.fps_status.setText("Works for apps started from now on." if text == "On." else text)
