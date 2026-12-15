# 图标（占位）

本目录现有图标是程序生成的占位图（深空灰底 + 浅蓝菱形），只为让
`tauri build` 的 bundler 能通过校验、CI 先跑通，**不是正式美术稿**。

文件与用途（与 `../tauri.conf.json` 的 `bundle.icon` 对应）：

| 文件 | 尺寸 | 用途 |
| --- | --- | --- |
| `32x32.png` | 32×32 | Linux / 通用小图标 |
| `128x128.png` | 128×128 | Linux / 通用 |
| `128x128@2x.png` | 256×256 | 高分屏 |
| `icon.png` | 512×512 | 通用大图（重新生成时的源图参考） |
| `icon.ico` | 多尺寸内嵌 | Windows |
| `icon.icns` | 128/256/512 内嵌 | macOS |

正式图标到位后，准备一张 1024×1024 的 PNG，一条命令重新生成全部尺寸
并覆盖本目录：

```bash
npx @tauri-apps/cli icon path/to/icon-1024.png
# 或：cargo tauri icon path/to/icon-1024.png
```
