"""Qt GUI 冒烟测试（v0.23，PCL2 式界面）：offscreen 平台构建主窗口并遍历全部页面。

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
        # 主页：PCL2 左侧启动面板 + 右侧卡片，无问候语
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
        # v0.23 照 PCL2：蓝主色 + 浅蓝底白卡 + 顶部导航五项
        self.assertEqual(gui_qt.T.ACCENT, "#0b5cad")
        self.assertEqual(gui_qt.T.TITLEBAR, "#0e6fd8")
        self.assertEqual(gui_qt.T.BG, "#d9e9f6")
        self.assertEqual(gui_qt.T.CARD, "#ffffff")
        self.assertEqual(gui_qt.T.R_CARD, 6)
        self.assertEqual(gui_qt.T.R_CTRL, 4)
        self.assertEqual([s[2] for s in SECTIONS],
                         ["启动", "下载", "联机", "设置", "更多"])
        self.assertTrue(hasattr(self.win, "titlebar"))
        self.assertTrue(hasattr(self.win, "latest_list"))
        self.assertIn("download", self.win._side_items)
        # unslop 审计防回潮：无大写眉题/装饰编号/符号状态/假图注
        for sign in ("AETHERIS —", "EST. 2026", "●", "★", "截图于",
                     "主世界 ·", "MINECRAFT 启动器", "#f16436"):
            self.assertNotIn(sign, src)
        # 主色固定 PCL 蓝，旧配置颜色一律迁移
        self.win._set_accent("#f16436")
        self.assertEqual(gui_qt.T.ACCENT, "#0b5cad")
        self.win._set_accent("#7c5cff")
        self.assertEqual(gui_qt.T.ACCENT, "#0b5cad")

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


if __name__ == "__main__":
    unittest.main()
