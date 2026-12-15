"""Qt GUI 冒烟测试（v0.23，Liquid Glass 界面）：offscreen 平台构建主窗口并遍历全部页面。

无 PySide6 或缺系统图形库时跳过（CI 已装 libegl 等，见 workflow）。
"""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication
    from mc_launcher.gui_qt import SECTIONS, MainWindow, qt_available
    _OK = qt_available()
except Exception:
    _OK = False


@unittest.skipUnless(_OK, "PySide6 不可用，跳过 Qt GUI 冒烟测试")
class TestQtGuiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        from mc_launcher.config import LauncherConfig
        cfg = LauncherConfig()
        cfg.selected_version = "1.21.4"
        cls.win = MainWindow(cfg)
        cls.win.show()
        cls.app.processEvents()

    @classmethod
    def tearDownClass(cls):
        cls.win.close()
        cls.app.processEvents()

    def test_five_primary_sections(self):
        self.assertEqual(len(SECTIONS), 5)
        total_subs = sum(len(s[3]) for s in SECTIONS)
        self.assertEqual(total_subs, 17)  # 原 17 页功能一个不少

    def test_all_pages_open(self):
        for section, _icon, _text, subs in SECTIONS:
            for page, _label in subs:
                self.win.show_section(section, page)
                self.app.processEvents()
                self.assertIn(page, self.win.pages)

    def test_home_and_launch_widgets(self):
        self.win.show_section("launch", "home")
        self.app.processEvents()
        # 主页：左侧玻璃启动面板 + 右侧玻璃卡片，无问候语
        self.assertTrue(hasattr(self.win, "home_launch_btn"))
        self.assertEqual(self.win.home_launch_btn.text(), "启动游戏")
        self.assertTrue(hasattr(self.win, "account_avatar"))
        self.assertTrue(hasattr(self.win, "home_version_combo"))
        self.assertTrue(hasattr(self.win, "installed_list"))
        self.assertFalse(hasattr(self.win, "hero_greet"))
        self.win.show_section("launch", "launch")
        self.app.processEvents()
        self.assertTrue(hasattr(self.win, "launch_btn"))
        self.assertTrue(hasattr(self.win, "version_combo"))

    def test_no_gradient_ai_look(self):
        from mc_launcher import gui_qt
        src = open(gui_qt.__file__, encoding="utf-8").read()
        self.assertNotIn("qlineargradient", src)
        self.assertNotIn("旅行者", src)
        # v0.23 Liquid Glass：系统蓝 + 玻璃材质 + 浮动胶囊顶栏
        self.assertEqual(gui_qt.T.ACCENT, "#0a84ff")
        self.assertEqual(gui_qt.T.R_CARD, 20)
        self.assertEqual(gui_qt.T.R_CTRL, 16)
        self.assertEqual([s[2] for s in SECTIONS],
                         ["启动", "下载", "联机", "设置", "更多"])
        self.assertTrue(hasattr(self.win, "titlebar"))
        self.assertIsInstance(self.win.titlebar, gui_qt.GlassFrame)
        self.assertTrue(hasattr(self.win, "latest_list"))
        self.assertIn("download", self.win._side_items)
        for sign in ("AETHERIS —", "EST. 2026", "●", "★", "截图于",
                     "主世界 ·", "MINECRAFT 启动器", "#f16436",
                     "#0b5cad"):
            self.assertNotIn(sign, src)
        # 主色固定系统蓝，旧配置颜色一律迁移
        self.win._set_accent("#f16436")
        self.assertEqual(gui_qt.T.ACCENT, "#0a84ff")
        self.win._set_accent("#7c5cff")
        self.assertEqual(gui_qt.T.ACCENT, "#0a84ff")

    def test_theme_toggle(self):
        self.win._set_theme_mode("dark")
        self.app.processEvents()
        self.assertTrue(self.win._dark)
        self.assertEqual(self.win.cfg.theme_mode, "dark")
        self.win._set_theme_mode("light")
        self.app.processEvents()
        self.assertFalse(self.win._dark)
        self.win._set_theme_mode("system")
        self.app.processEvents()
        self.assertEqual(self.win._theme_mode, "system")
        self.assertEqual(self.win.cfg.theme_mode, "system")

    def test_launch_precheck_alerts_without_download(self):
        # 未登录点启动：主页明确提示+引导，不启动后台下载
        from unittest import mock
        self.win.show_section("launch", "home")
        self.win.profile = None
        with mock.patch("mc_launcher.accounts.AccountStore") as store:
            store.return_value.active.return_value = None
            self.win.launch_async()
        self.app.processEvents()
        self.assertIsNone(self.win._launch_worker)
        self.assertFalse(self.win.home_alert.isHidden())
        self.assertIn("登录", self.win.home_alert.text())
        self.assertEqual(self.win.home_alert_btn.text(), "去登录")
        self.assertTrue(self.win.home_launch_btn.isEnabled())
        self.win._hide_home_alert()

    def test_worker_is_daemon_thread_not_qthread(self):
        # 加载期关窗崩溃回归：后台必须是 daemon 线程
        import threading
        import time
        from mc_launcher.gui_qt import Worker
        worker = Worker(lambda log, prog: time.sleep(5))
        worker.start()
        self.assertTrue(worker._thread.daemon)
        self.assertTrue(worker.isRunning())
        worker.request_cancel()
        worker.disconnect()  # 关窗路径：不等待、不崩溃
        self.assertTrue(worker.cancelled)

    def test_memory_slider_track_click_steps_not_jumps(self):
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtTest import QTest
        self.win.show_section("launch", "launch")
        self.app.processEvents()
        slider = self.win.memory_slider
        slider.setValue(2048)
        QTest.mouseClick(slider, Qt.LeftButton,
                         pos=QPoint(slider.width() - 2, slider.height() // 2))
        self.app.processEvents()
        self.assertLessEqual(slider.value(), 2048 + 256)
        self.assertEqual(self.win.cfg.memory_mb, slider.value())

    def test_download_all_versions_and_home_progress_widgets(self):
        self.win.show_section("content", "download")
        self.app.processEvents()
        self.assertTrue(hasattr(self.win, "all_versions_list"))
        self.assertTrue(hasattr(self.win, "all_versions_search"))
        self.assertTrue(hasattr(self.win, "home_progress"))
        self.assertTrue(hasattr(self.win, "home_cancel_btn"))


if __name__ == "__main__":
    unittest.main()
