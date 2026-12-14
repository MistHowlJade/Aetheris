"""CI 诊断：在 GitHub Actions 中把失败用例以 annotation 形式输出，
方便在无日志权限时也能从 annotations API 定位跨平台失败。"""
import os
import unittest

if os.environ.get("GITHUB_ACTIONS") == "true" and not getattr(
        unittest.TextTestResult, "_aetheris_diag", False):
    unittest.TextTestResult._aetheris_diag = True
    _orig_add_failure = unittest.TextTestResult.addFailure
    _orig_add_error = unittest.TextTestResult.addError

    def _annotate(kind, test, err):
        try:
            msg = f"{kind} {test.id()}: {err[0].__name__}: {err[1]}"
            msg = msg.encode("ascii", "backslashreplace").decode("ascii")
            msg = msg.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error::{msg[:900]}", flush=True)
        except Exception:
            pass

    def _add_failure(self, test, err):
        _annotate("FAIL", test, err)
        return _orig_add_failure(self, test, err)

    def _add_error(self, test, err):
        _annotate("ERROR", test, err)
        return _orig_add_error(self, test, err)

    unittest.TextTestResult.addFailure = _add_failure
    unittest.TextTestResult.addError = _add_error
