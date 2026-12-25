from PyQt6.QtCore import (
    QEasingCurve, QObject, QParallelAnimationGroup, QPoint, QPropertyAnimation, QRect, Qt
)
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

from Application.styles import load_stylesheet
from Application.ui.Settings.DebugLogging import log_warning


class TransitionProxy(QLabel):
    """A picture of a widget that grows or shrinks during a page change."""

    def paintEvent(self, event):
        """Skip the smallest steps: Qt cannot scale a picture to less than one pixel."""
        picture = self.pixmap().size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        if not picture.isEmpty():
            super().paintEvent(event)


class PageTransitions(QObject):
    """Animations between Home, its pages and tabs, and Settings."""

    def __init__(self, shell):
        """Prepare for the given shell window."""
        super().__init__(shell)
        self.shell = shell
        self._home_page_slide_group = None
        self._home_page_slide_overlay = None

    def stop_home_page_slide(self):
        """End a page change that is still sliding."""
        if self._home_page_slide_group is not None:
            self._home_page_slide_group.stop()
            self._home_page_slide_group.deleteLater()
            self._home_page_slide_group = None
        if self._home_page_slide_overlay is not None:
            self._home_page_slide_overlay.hide()
            self._home_page_slide_overlay.deleteLater()
            self._home_page_slide_overlay = None

    def animate_transition_to_settings(self):
        """Animate home-to-settings: shrink and fade snapshots of the home widgets
        into the corner, then expand a snapshot of the settings page to full size.
        """
        self.shell.is_animating = True

        home_widgets = []
        if hasattr(self.shell, 'title_label') and self.shell.title_label.isVisible():
            home_widgets.append(self.shell.title_label)
        if hasattr(self.shell, 'power_btn') and self.shell.power_btn.isVisible():
            home_widgets.append(self.shell.power_btn)
        if hasattr(self.shell, 'battery_indicator') and self.shell.battery_indicator.isVisible():
            home_widgets.append(self.shell.battery_indicator)

        if hasattr(self.shell, 'apps_layout'):
            for i in range(self.shell.apps_layout.count()):
                item = self.shell.apps_layout.itemAt(i)
                if item and item.widget() and item.widget().isVisible():
                    home_widgets.append(item.widget())

        if hasattr(self.shell, 'clock_label') and self.shell.clock_label.isVisible():
            home_widgets.append(self.shell.clock_label)
        if hasattr(self.shell, 'weather_label') and self.shell.weather_label.isVisible():
            home_widgets.append(self.shell.weather_label)
        if hasattr(self.shell, 'cast_label') and self.shell.cast_label.isVisible():
            home_widgets.append(self.shell.cast_label)
        if hasattr(self.shell, 'config_btn') and self.shell.config_btn.isVisible():
            home_widgets.append(self.shell.config_btn)

        proxies = []
        target_corner = QRect(0, self.shell.content_widget.height(), 0, 0)
        disintegrate_group = QParallelAnimationGroup(self.shell)

        for w in home_widgets:
            pixmap = QPixmap(w.size())
            pixmap.fill(Qt.GlobalColor.transparent)
            w.render(pixmap)
            if pixmap.isNull():
                pixmap = w.grab()

            global_pos = w.mapToGlobal(QPoint(0, 0))
            local_pos = self.shell.content_widget.mapFromGlobal(global_pos)
            start_rect = QRect(local_pos.x(), local_pos.y(), w.width(), w.height())

            proxy = TransitionProxy(self.shell.content_widget)
            proxy.setObjectName("transitionProxy")
            proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            proxy.setStyleSheet(load_stylesheet())
            proxy.setPixmap(pixmap)
            proxy.setScaledContents(True)
            proxy.setGeometry(start_rect)
            proxy.show()
            proxy.raise_()

            op_effect = QGraphicsOpacityEffect(proxy)
            proxy.setGraphicsEffect(op_effect)

            proxies.append(proxy)

            anim_geom = QPropertyAnimation(proxy, b"geometry")
            anim_geom.setDuration(330)
            anim_geom.setStartValue(start_rect)
            anim_geom.setEndValue(target_corner)
            anim_geom.setEasingCurve(QEasingCurve.Type.InCubic)

            anim_op = QPropertyAnimation(op_effect, b"opacity")
            anim_op.setDuration(330)
            anim_op.setStartValue(1.0)
            anim_op.setEndValue(0.0)

            disintegrate_group.addAnimation(anim_geom)
            disintegrate_group.addAnimation(anim_op)

        self.shell.stacked_widget.setVisible(False)
        self.shell.build_settings_view(self.shell.config.get("_advanced_mode", False))

        def on_disintegrate_done():
            """Dispose of the home widget proxies, then start expanding the settings snapshot."""
            for p in proxies:
                p.hide()
                p.clear()
                p.deleteLater()

            def start_expand_settings():
                """Grow a rendered snapshot of the settings page from the corner to full size."""
                corner_rect = QRect(0, self.shell.content_widget.height(), 0, 0)
                full_rect = QRect(0, 0, self.shell.content_widget.width(), self.shell.content_widget.height())

                self.shell.stacked_widget.setCurrentWidget(self.shell.settings_page)
                self.shell.settings_page.resize(self.shell.content_widget.size())
                self.shell.settings_page.ensurePolished()

                settings_pixmap = QPixmap(self.shell.content_widget.size())
                settings_pixmap.fill(Qt.GlobalColor.transparent)
                self.shell.settings_page.render(settings_pixmap)

                if settings_pixmap.isNull() or settings_pixmap.width() == 0:
                    settings_pixmap = self.shell.settings_page.grab()

                settings_proxy = TransitionProxy(self.shell.content_widget)
                settings_proxy.setObjectName("transitionProxy")
                settings_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                settings_proxy.setStyleSheet(load_stylesheet())
                settings_proxy.setPixmap(settings_pixmap)
                settings_proxy.setScaledContents(True)
                settings_proxy.setGeometry(corner_rect)
                settings_proxy.show()
                settings_proxy.raise_()

                settings_op = QGraphicsOpacityEffect(settings_proxy)
                settings_proxy.setGraphicsEffect(settings_op)
                settings_op.setOpacity(0.0)

                expand_group = QParallelAnimationGroup(self.shell)

                anim_s_geom = QPropertyAnimation(settings_proxy, b"geometry")
                anim_s_geom.setDuration(360)
                anim_s_geom.setStartValue(corner_rect)
                anim_s_geom.setEndValue(full_rect)
                anim_s_geom.setEasingCurve(QEasingCurve.Type.OutCubic)

                anim_s_op = QPropertyAnimation(settings_op, b"opacity")
                anim_s_op.setDuration(360)
                anim_s_op.setStartValue(0.0)
                anim_s_op.setEndValue(1.0)

                expand_group.addAnimation(anim_s_geom)
                expand_group.addAnimation(anim_s_op)

                def on_expand_done():
                    """Show the real settings page, remove the snapshot proxy and restore focus."""
                    self.shell.stacked_widget.setVisible(True)
                    self.shell.settings_page.show()
                    settings_proxy.hide()
                    settings_proxy.clear()
                    settings_proxy.deleteLater()
                    self.shell.is_animating = False
                    self.shell.update()
                    self.shell.stacked_widget.update()
                    if hasattr(self.shell, 'current_settings_widget') and hasattr(self.shell.current_settings_widget, 'focus_current_menu_item'):
                        self.shell.current_settings_widget.focus_current_menu_item()
                    elif hasattr(self.shell, 'back_btn'):
                        self.shell.back_btn.setFocus()

                expand_group.finished.connect(on_expand_done)
                self._active_anim = expand_group
                expand_group.start()

            start_expand_settings()

        disintegrate_group.finished.connect(on_disintegrate_done)
        self._active_anim = disintegrate_group
        disintegrate_group.start()

    def animate_transition_to_home(self):
        """Animate settings-to-home: collapse and fade a snapshot of the settings
        page, then grow a snapshot of the rebuilt home page back to full size.
        """
        self.shell.is_animating = True

        full_rect = QRect(0, 0, self.shell.content_widget.width(), self.shell.content_widget.height())
        corner_rect = QRect(0, self.shell.content_widget.height(), 0, 0)

        settings_pixmap = QPixmap(self.shell.content_widget.size())
        settings_pixmap.fill(Qt.GlobalColor.transparent)
        self.shell.settings_page.render(settings_pixmap)
        if settings_pixmap.isNull():
            settings_pixmap = self.shell.settings_page.grab()

        settings_proxy = TransitionProxy(self.shell.content_widget)
        settings_proxy.setObjectName("transitionProxy")
        settings_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        settings_proxy.setStyleSheet(load_stylesheet())
        settings_proxy.setPixmap(settings_pixmap)
        settings_proxy.setScaledContents(True)
        settings_proxy.setGeometry(full_rect)
        settings_proxy.show()
        settings_proxy.raise_()

        self.shell.stacked_widget.setVisible(False)

        settings_op = QGraphicsOpacityEffect(settings_proxy)
        settings_proxy.setGraphicsEffect(settings_op)

        collapse_group = QParallelAnimationGroup(self.shell)

        anim_s_geom = QPropertyAnimation(settings_proxy, b"geometry")
        anim_s_geom.setDuration(290)
        anim_s_geom.setStartValue(full_rect)
        anim_s_geom.setEndValue(corner_rect)
        anim_s_geom.setEasingCurve(QEasingCurve.Type.InCubic)

        anim_s_op = QPropertyAnimation(settings_op, b"opacity")
        anim_s_op.setDuration(290)
        anim_s_op.setStartValue(1.0)
        anim_s_op.setEndValue(0.0)

        collapse_group.addAnimation(anim_s_geom)
        collapse_group.addAnimation(anim_s_op)

        def on_collapse_done():
            """Dispose of the settings snapshot proxy, then start restoring the home page."""
            settings_proxy.hide()
            settings_proxy.clear()
            settings_proxy.deleteLater()

            def start_restore_home():
                """Rebuild the home page and grow its rendered snapshot from the corner to full size."""
                self.shell.refresh_applications_view()
                self.shell.stacked_widget.setCurrentWidget(self.shell.home_page)
                self.shell.home_page.resize(self.shell.content_widget.size())
                self.shell.home_page.ensurePolished()

                home_pixmap = QPixmap(self.shell.content_widget.size())
                home_pixmap.fill(Qt.GlobalColor.transparent)
                self.shell.home_page.render(home_pixmap)

                if home_pixmap.isNull() or home_pixmap.width() == 0:
                    home_pixmap = self.shell.home_page.grab()

                home_proxy = TransitionProxy(self.shell.content_widget)
                home_proxy.setObjectName("transitionProxy")
                home_proxy.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
                home_proxy.setStyleSheet(load_stylesheet())
                home_proxy.setPixmap(home_pixmap)
                home_proxy.setScaledContents(True)
                home_proxy.setGeometry(corner_rect)
                home_proxy.show()
                home_proxy.raise_()

                home_op = QGraphicsOpacityEffect(home_proxy)
                home_proxy.setGraphicsEffect(home_op)
                home_op.setOpacity(0.0)

                restore_group = QParallelAnimationGroup(self.shell)

                anim_geom = QPropertyAnimation(home_proxy, b"geometry")
                anim_geom.setDuration(340)
                anim_geom.setStartValue(corner_rect)
                anim_geom.setEndValue(full_rect)
                anim_geom.setEasingCurve(QEasingCurve.Type.OutCubic)

                anim_op = QPropertyAnimation(home_op, b"opacity")
                anim_op.setDuration(340)
                anim_op.setStartValue(0.0)
                anim_op.setEndValue(1.0)

                restore_group.addAnimation(anim_geom)
                restore_group.addAnimation(anim_op)

                def on_restore_done():
                    """Show the real home page, remove the snapshot proxy and finish the animation."""
                    self.shell.stacked_widget.setVisible(True)
                    self.shell.home_page.show()
                    home_proxy.hide()
                    home_proxy.clear()
                    home_proxy.deleteLater()
                    self.shell.is_animating = False
                    self.shell.update()
                    self.shell.stacked_widget.update()
                    self.shell.focus_waiting_tile()

                restore_group.finished.connect(on_restore_done)
                self._active_anim = restore_group
                restore_group.start()

            start_restore_home()

        collapse_group.finished.connect(on_collapse_done)
        self._active_anim = collapse_group
        collapse_group.start()

    def _animate_home_page_slide(self, previous, direction):
        """Slide snapshots of the previous and current tile pages across a temporary overlay to animate the page change."""
        size = self.shell.apps_container.size()
        if size.width() <= 0 or size.height() <= 0:
            return
        current = self.shell.apps_container.grab()
        if current.isNull():
            return
        overlay = QWidget(self.shell.home_tab)
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        overlay.setGeometry(QRect(self.shell.apps_container.mapTo(self.shell.home_tab, QPoint(0, 0)), size))
        old_image = QLabel(overlay)
        old_image.setPixmap(previous)
        old_image.resize(size)
        new_image = QLabel(overlay)
        new_image.setPixmap(current)
        new_image.resize(size)
        new_image.move(direction * size.width(), 0)
        overlay.show()
        overlay.raise_()
        duration = self.shell.config.get("_home_page_animation_ms", 220)
        if not isinstance(duration, int) or isinstance(duration, bool) or not 100 <= duration <= 1000:
            log_warning(f"Invalid Home page animation duration {duration!r}; using 220 ms.")
            duration = 220
        group = QParallelAnimationGroup(self.shell)
        for label, start, end in (
            (old_image, QPoint(0, 0), QPoint(-direction * size.width(), 0)),
            (new_image, QPoint(direction * size.width(), 0), QPoint(0, 0)),
        ):
            animation = QPropertyAnimation(label, b"pos", group)
            animation.setDuration(duration)
            animation.setStartValue(start)
            animation.setEndValue(end)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            group.addAnimation(animation)
        self._home_page_slide_group = group
        self._home_page_slide_overlay = overlay

        def finish():
            """Dispose of the slide overlay and animation group once the slide ends."""
            overlay.deleteLater()
            group.deleteLater()
            self._home_page_slide_group = None
            self._home_page_slide_overlay = None

        group.finished.connect(finish)
        group.start()

    def animate_home_transition(self, *_args):
        """Fade in the newly selected home tab when animations are enabled."""
        if not self.shell.animations_enabled() or not hasattr(self.shell, "home_tabs"):
            return
        page = self.shell.home_tabs.currentWidget()
        if page is None or not page.isVisible() or page.graphicsEffect() is not None:
            return
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        effect.setOpacity(0.0)
        animation = QPropertyAnimation(effect, b"opacity", self.shell)
        animation.setDuration(220)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation.finished.connect(lambda target=page: target.setGraphicsEffect(None))
        animation.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
