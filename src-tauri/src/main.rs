// Aetheris Tauri 桌面壳（最小实现）。
//
// 架构：本壳不含业务逻辑。启动时拉起 Python sidecar `aetheris-core serve`
// （PyInstaller 打包，见仓库根目录 Aetheris-core.spec），sidecar 在本机
// 127.0.0.1 上起 HTTP 服务并托管 frontend/dist，然后在 stdout 打印一行
// JSON 握手：{"port": <u16>, "token": "<string>"}。壳读到握手后把 webview
// 导航到 http://127.0.0.1:<port>/?token=<token>，前端之后只走 HTTP 与
// sidecar 通信，不使用 Tauri IPC（故 capabilities 只给 core:default）。
//
// 约定（与 sidecar 实现方对齐，改一处要改两处）：
// - sidecar 固定以参数 `serve` 启动；握手 JSON 是 stdout 中第一行可解析为
//   {port, token} 的行（之前的杂散输出会被当作日志转发到 stderr）。
// - 握手之后 sidecar 的 stdout/stderr 全部转发到本进程 stderr，避免管道堵死。
// - 关闭窗口时壳先关 sidecar 的 stdin 并短暂等待、再 kill。sidecar 若监听
//   stdin EOF 自行退出，可避免 PyInstaller onefile 子进程变孤儿；不监听也
//   无妨，超时后照样 kill。
//
// 不用 tauri-plugin-shell：std::process 足够，权限面最小。

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{BufRead, BufReader};
use std::path::PathBuf;
use std::process::{Child, Command, Stdio};
use std::sync::{mpsc, Mutex};
use std::time::Duration;

use serde::Deserialize;
use tauri::{Manager, WebviewUrl, WebviewWindowBuilder};

/// sidecar 握手行：{"port": N, "token": "..."}
#[derive(Debug, Deserialize)]
struct Handshake {
    port: u16,
    token: String,
}

/// 持有 sidecar 子进程，窗口关闭 / 应用退出时杀掉。
struct Sidecar(Mutex<Option<Child>>);

fn sidecar_file_name() -> &'static str {
    if cfg!(windows) {
        "aetheris-core.exe"
    } else {
        "aetheris-core"
    }
}

/// 定位 sidecar 二进制。
///
/// 打包后 Tauri 把 externalBin 放在主程序同目录（Windows 安装目录、
/// macOS .app/Contents/MacOS、Linux AppImage 的 usr/bin），去掉 target
/// triple 后缀，故按 current_exe 同目录查找。开发期可用环境变量
/// AETHERIS_CORE_PATH 指向任意位置的 aetheris-core（如 PyInstaller 产物）。
fn sidecar_path() -> PathBuf {
    if let Ok(p) = std::env::var("AETHERIS_CORE_PATH") {
        if !p.trim().is_empty() {
            return PathBuf::from(p);
        }
    }
    let exe_dir = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|d| d.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."));
    let primary = exe_dir.join(sidecar_file_name());
    if primary.exists() {
        return primary;
    }
    // 兜底：个别打包布局下 sidecar 可能在同目录的 binaries/ 子目录里。
    let fallback = exe_dir.join("binaries").join(sidecar_file_name());
    if fallback.exists() {
        return fallback;
    }
    primary // 都不存在时返回首选路径，让报错信息指向它
}

/// 拉起 sidecar 并等待握手行（最长 30 秒，容忍 PyInstaller onefile
/// 首次解压与 Windows 杀软扫描的延迟）。
fn spawn_sidecar() -> Result<(Child, Handshake), String> {
    let path = sidecar_path();
    let mut cmd = Command::new(&path);
    cmd.arg("serve")
        .stdin(Stdio::piped()) // 持有 stdin：关闭它即通知 sidecar 退出
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = cmd
        .spawn()
        .map_err(|e| format!("无法启动 sidecar {}：{e}", path.display()))?;

    // stderr 持续转发，避免管道填满后 sidecar 阻塞。
    if let Some(stderr) = child.stderr.take() {
        std::thread::spawn(move || {
            for line in BufReader::new(stderr).lines() {
                match line {
                    Ok(line) => eprintln!("[aetheris-core] {line}"),
                    Err(_) => break,
                }
            }
        });
    }

    let stdout = child
        .stdout
        .take()
        .ok_or_else(|| "sidecar stdout 不可用".to_string())?;
    let (tx, rx) = mpsc::channel::<Option<Handshake>>();
    std::thread::spawn(move || {
        let mut sent = false;
        for line in BufReader::new(stdout).lines() {
            let line = match line {
                Ok(line) => line,
                Err(_) => break,
            };
            if !sent {
                if let Ok(hs) = serde_json::from_str::<Handshake>(line.trim()) {
                    if hs.port != 0 && !hs.token.is_empty() {
                        let _ = tx.send(Some(hs));
                        sent = true;
                        continue;
                    }
                }
            }
            eprintln!("[aetheris-core] {line}");
        }
        if !sent {
            let _ = tx.send(None); // sidecar 在握手前就退出了
        }
    });

    match rx.recv_timeout(Duration::from_secs(30)) {
        Ok(Some(handshake)) => Ok((child, handshake)),
        Ok(None) => {
            let _ = child.kill();
            let _ = child.wait();
            Err("sidecar 在报告端口前已退出（详见 stderr 日志）".to_string())
        }
        Err(_) => {
            let _ = child.kill();
            let _ = child.wait();
            Err("等待 sidecar 握手超时（30 秒）".to_string())
        }
    }
}

/// 杀掉 sidecar：先关 stdin 给它自行退出的机会（最多约 1 秒），再强杀。
fn kill_sidecar(app: &tauri::AppHandle) {
    let Some(state) = app.try_state::<Sidecar>() else {
        return;
    };
    let Ok(mut guard) = state.0.lock() else {
        return;
    };
    let Some(mut child) = guard.take() else {
        return;
    };
    drop(child.stdin.take());
    for _ in 0..10 {
        match child.try_wait() {
            Ok(Some(_)) => return,
            Ok(None) => std::thread::sleep(Duration::from_millis(100)),
            Err(_) => break,
        }
    }
    let _ = child.kill();
    let _ = child.wait();
}

/// 最小百分号编码（只保留 RFC 3986 unreserved 字符），用于 token 与错误页。
fn percent_encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char)
            }
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

fn main() {
    // 先拉 sidecar 再建窗口，避免先闪出无 token 的前端页面。
    let (child, url_string) = match spawn_sidecar() {
        Ok((child, hs)) => (
            Some(child),
            format!(
                "http://127.0.0.1:{}/?token={}",
                hs.port,
                percent_encode(&hs.token)
            ),
        ),
        Err(e) => {
            eprintln!("Aetheris 启动失败：{e}");
            let html = format!(
                "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\">\
                 <title>Aetheris</title>\
                 <body style=\"font-family:sans-serif;margin:3rem;line-height:1.6\">\
                 <h1>Aetheris 启动失败</h1><p>{e}</p>\
                 <p>请确认 aetheris-core 与 Aetheris 在同一目录，或重新安装。</p>\
                 </body></html>"
            );
            (None, format!("data:text/html;charset=utf-8,{}", percent_encode(&html)))
        }
    };
    let url: tauri::Url = url_string
        .parse()
        .unwrap_or_else(|_| "about:blank".parse().expect("about:blank 应可解析"));

    let app = tauri::Builder::default()
        .manage(Sidecar(Mutex::new(child)))
        .on_window_event(|window, event| {
            if matches!(
                event,
                tauri::WindowEvent::CloseRequested { .. } | tauri::WindowEvent::Destroyed
            ) {
                kill_sidecar(window.app_handle());
            }
        })
        .setup(move |app| {
            WebviewWindowBuilder::new(app, "main", WebviewUrl::External(url))
                .title("Aetheris")
                .inner_size(1280.0, 800.0)
                .min_inner_size(960.0, 600.0)
                .build()?;
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("构建 Aetheris 应用失败");

    app.run(|app_handle, event| {
        if matches!(event, tauri::RunEvent::Exit) {
            kill_sidecar(app_handle);
        }
    });
}
