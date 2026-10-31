// 筍記（原 Distil）桌面外殼：
// 1. 開 splash 視窗（tauri.conf.json 定義，載 ui/loading.html）
// 2. 選一個空埠，spawn PyInstaller 打包的後端（resources/backend/）
// 3. 輪詢 /health 直到就緒 → 開主視窗指向 http://127.0.0.1:<port>/ → 關 splash
// 4. 退出時把後端整棵進程樹殺掉（後端會再 spawn claude 子進程；Windows 走
//    taskkill /T，Unix 走自建 process group + killpg，兩邊都不能只殺 python 本體）
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::PathBuf;
use std::process::{Child, Command};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::{AppHandle, Manager, WindowEvent};

struct BackendChild(Mutex<Option<Child>>);

fn pick_port() -> u16 {
    TcpListener::bind("127.0.0.1:0")
        .expect("無法取得本機埠")
        .local_addr()
        .unwrap()
        .port()
}

/// 極簡 HTTP GET /health：不拉 reqwest 依賴，60 秒內每 400ms 試一次。
fn wait_health(port: u16, timeout: Duration) -> bool {
    let deadline = Instant::now() + timeout;
    while Instant::now() < deadline {
        if let Ok(mut s) = TcpStream::connect(("127.0.0.1", port)) {
            let _ = s.set_read_timeout(Some(Duration::from_secs(2)));
            let req = format!("GET /health HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n");
            if s.write_all(req.as_bytes()).is_ok() {
                let mut buf = String::new();
                let _ = s.read_to_string(&mut buf);
                if buf.contains(" 200 ") {
                    return true;
                }
            }
        }
        std::thread::sleep(Duration::from_millis(400));
    }
    false
}

/// 後端執行檔位置：resources/backend/（onedir 內容直接進來）或
/// resources/backend/ainote-backend/（整個資料夾被複製進來）都找得到。
fn backend_exe(resource_dir: &PathBuf) -> Option<PathBuf> {
    let name = if cfg!(windows) { "ainote-backend.exe" } else { "ainote-backend" };
    for candidate in [
        resource_dir.join("backend").join(name),
        resource_dir.join("backend").join("ainote-backend").join(name),
    ] {
        if candidate.is_file() {
            return Some(candidate);
        }
    }
    None
}

fn spawn_backend(exe: &PathBuf, port: u16) -> std::io::Result<Child> {
    // macOS/Linux：資源複製可能掉執行位元，先補回
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        if let Ok(meta) = std::fs::metadata(exe) {
            let mut perm = meta.permissions();
            perm.set_mode(0o755);
            let _ = std::fs::set_permissions(exe, perm);
        }
    }
    let mut cmd = Command::new(exe);
    cmd.arg(port.to_string());
    if let Some(dir) = exe.parent() {
        cmd.current_dir(dir);
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW：不閃黑色主控台
    }
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        // 自成 process group（pgid == 後端 pid）：關閉時 killpg 才收得到
        // python 底下的 claude 子進程，否則它們會變孤兒繼續跑
        cmd.process_group(0);
    }
    cmd.spawn()
}

fn kill_backend(app: &AppHandle) {
    if let Some(state) = app.try_state::<BackendChild>() {
        if let Some(mut child) = state.0.lock().unwrap().take() {
            #[cfg(windows)]
            {
                use std::os::windows::process::CommandExt;
                // /T：整棵進程樹（python 底下可能還掛著 claude.exe）
                let _ = Command::new("taskkill")
                    .args(["/PID", &child.id().to_string(), "/T", "/F"])
                    .creation_flags(0x0800_0000)
                    .status();
            }
            #[cfg(not(windows))]
            {
                // spawn 時已設 process_group(0)，pgid == pid。先 TERM 讓 uvicorn / SQLite
                // 正常收尾，3 秒沒退再 KILL 整組——只 child.kill() 會留下孤兒 claude 進程
                let pgid = child.id() as i32;
                unsafe { libc::killpg(pgid, libc::SIGTERM) };
                let deadline = Instant::now() + Duration::from_secs(3);
                while Instant::now() < deadline {
                    if matches!(child.try_wait(), Ok(Some(_))) {
                        break;
                    }
                    std::thread::sleep(Duration::from_millis(100));
                }
                unsafe { libc::killpg(pgid, libc::SIGKILL) };
                let _ = child.kill();
            }
            let _ = child.wait();
        }
    }
}

fn show_error_and_exit(app: &AppHandle, message: &str) {
    eprintln!("[distil] {message}");
    if let Some(splash) = app.get_webview_window("splash") {
        let _ = splash.eval(&format!(
            "document.body.innerHTML = '<div style=\"font-family:sans-serif;padding:2em;text-align:center\">{}</div>'",
            message.replace('\'', "\\'")
        ));
    }
    std::thread::sleep(Duration::from_secs(15));
    app.exit(1);
}

fn main() {
    tauri::Builder::default()
        // 防雙開：首次啟動等防毒掃描 10-30 秒，使用者常不耐煩再點一次圖示 →
        // 兩個後端各自選埠同時跑 worker，搶同一顆 SQLite、雙倍燒額度。
        // 第二個實例不啟動，改聚焦既有視窗。必須註冊在最前面。
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            for label in ["main", "splash"] {
                if let Some(win) = app.get_webview_window(label) {
                    let _ = win.unminimize();
                    let _ = win.set_focus();
                    break;
                }
            }
        }))
        .setup(|app| {
            let handle = app.handle().clone();
            let resource_dir = app.path().resource_dir().expect("找不到資源目錄");

            std::thread::spawn(move || {
                let Some(exe) = backend_exe(&resource_dir) else {
                    show_error_and_exit(&handle, "安裝不完整：找不到後端程式（backend/ainote-backend）。請重新安裝。");
                    return;
                };
                let port = pick_port();
                let child = match spawn_backend(&exe, port) {
                    Ok(c) => c,
                    Err(e) => {
                        show_error_and_exit(&handle, &format!("後端啟動失敗：{e}"));
                        return;
                    }
                };
                handle.manage(BackendChild(Mutex::new(Some(child))));

                if !wait_health(port, Duration::from_secs(90)) {
                    kill_backend(&handle);
                    show_error_and_exit(&handle, "後端在 90 秒內沒有就緒。防毒軟體可能正在掃描，請再開一次；持續失敗請聯絡開發者。");
                    return;
                }

                let url: tauri::Url = format!("http://127.0.0.1:{port}/").parse().unwrap();
                let main_win = tauri::WebviewWindowBuilder::new(&handle, "main", tauri::WebviewUrl::External(url))
                    .title("筍記")
                    .inner_size(1360.0, 880.0)
                    .min_inner_size(960.0, 640.0)
                    .center()
                    .build();
                if main_win.is_err() {
                    kill_backend(&handle);
                    show_error_and_exit(&handle, "無法建立主視窗。");
                    return;
                }
                if let Some(splash) = handle.get_webview_window("splash") {
                    let _ = splash.close();
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main" {
                if let WindowEvent::Destroyed = event {
                    kill_backend(&window.app_handle());
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("Tauri 啟動失敗")
        .run(|app_handle, event| {
            // macOS 的 Cmd+Q / Dock「結束」不一定經過 window Destroyed，
            // 這裡在 app 退出前兜底再殺一次（kill_backend 內已 take()，重複呼叫安全）
            if let tauri::RunEvent::Exit = event {
                kill_backend(app_handle);
            }
        });
}
