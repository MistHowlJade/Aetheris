"""Qt GUI 冒烟测试（v0.19）：offscreen 平台构建主窗口并遍历全部页面。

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
        self.assertTrue(hasattr(self.win, "hero_launch_btn"))
        self.win.show_section("launch", "launch")
        self.app.processEvents()
        self.assertTrue(hasattr(self.win, "launch_btn"))
        self.assertTrue(hasattr(self.win, "version_combo"))

    def test_theme_toggle(self):
        self.win._toggle_theme()
        self.app.processEvents()
        self.assertTrue(self.win._dark)
        self.win._toggle_theme()
        self.app.processEvents()
        self.assertFalse(self.win._dark)


if __name__ == "__main__":
    unittest.main()
