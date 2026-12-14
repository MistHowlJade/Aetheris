"""测试包。"""
import os

# 测试不写真实启动器状态（历史/下载记录/公告缓存）
os.environ.setdefault("SPRUCE_NO_STATE_RECORD", "1")
