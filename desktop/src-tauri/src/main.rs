// 筍記（原 Distil）桌面外殼：
// 1. 開 splash 視窗（tauri.conf.json 定義，載 ui/loading.html）
// 2. 決定埠（config.json 的 desktop_port，預設 8710；被佔往上找，結果寫回），
//    spawn PyInstaller 打包的後端（resources/backend/）
// 3. 輪詢 /health 直到就緒 → 建主視窗（先藏著）指向 http://127.0.0.1:<port>/
//    → 頁面載完才 show、關 splash（夜筍使用者不會先看到一片白）
// 4. 退出時把後端整棵進程樹殺掉（後端會再 spawn claude 子進程；Windows 走
//    taskkill /T，Unix 走自建 process group + killpg，兩邊都不能只殺 python 本體）
//
// 殼層系統行為（.uiux-win/04-互動/技術選型決定.md，2026-11-01 多米勾「補」的 10 項）：
// 固定埠（localStorage origin 穩定）、視窗位置大小記憶（tauri-plugin-window-state）、
// 啟動不閃白、文字大小跟系統、Ctrl+加減與 Ctrl+滾輪縮放關掉、HTML5 拖檔。
// 深淺色跟系統、Ctrl+S／P／F5／F 攔截、預設右鍵、user-select 在前端（AppShell、globals.css）。
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::io::{Read, Write};
use std::net::{TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use tauri::webview::PageLoadEvent;
use tauri::{AppHandle, Manager, WebviewWindow, WindowEvent};
use tauri_plugin_window_state::StateFlags;

struct BackendChild(Mutex<Option<Child>>);
struct BackendPort(u16);

/// 關視窗後正在等後端把同步資料夾寫完。這段期間又點了一次圖示就設回 false，不結束。
static CLOSING: AtomicBool = AtomicBool::new(false);
/// 同步寫完最多等多久。寫不完也不會壞：正在用的資料庫在本機，下次打開會再寫。
const SYNC_ON_CLOSE_TIMEOUT: Duration = Duration::from_secs(180);

/// 固定埠：後端 run_desktop.py 的預設也是 8710，兩邊要一致。
const DEFAULT_PORT: u16 = 8710;
/// 被佔時往上最多找這麼多個，再不行才讓 OS 隨機配。
const PORT_SCAN_SPAN: u16 = 50;
/// 頁面 Finished 事件沒來（例如前端 JS 炸掉）時，最多藏這麼久就強制把主視窗亮出來。
const REVEAL_FALLBACK: Duration = Duration::from_secs(8);

type ConfigMap = serde_json::Map<String, serde_json::Value>;

// ── 固定埠與 config.json ─────────────────────────────────────────────────────

fn config_file(app: &AppHandle) -> Option<PathBuf> {
    // 開發用：debug build 設 SUNJI_HOME 指到假的家目錄，驗殼層時不會動到真的設定與筆記庫
    #[cfg(debug_assertions)]
    if let Some(home) = std::env::var_os("SUNJI_HOME") {
        return Some(PathBuf::from(home).join(".ainote").join("config.json"));
    }
    app.path()
        .home_dir()
        .ok()
        .map(|home| home.join(".ainote").join("config.json"))
}

/// 讀 ~/.ainote/config.json。檔案不存在 → 空物件；壞檔 → None。
/// 壞檔不在這裡「洗白」：後端 load_config 會把它改名成 .corrupt 保留現場，
/// Rust 這邊若寫回新檔，使用者的 API 金鑰與旋鈕就永久消失。
fn read_config(path: &Path) -> Option<ConfigMap> {
    if !path.exists() {
        return Some(ConfigMap::new());
    }
    let text = std::fs::read_to_string(path).ok()?;
    match serde_json::from_str::<serde_json::Value>(&text) {
        Ok(serde_json::Value::Object(map)) => Some(map),
        _ => None,
    }
}

/// 原子寫入（tmp + rename），跟後端 save_config 同一套；寫到一半斷電不會留半截檔。
fn write_config(path: &Path, cfg: &ConfigMap) -> std::io::Result<()> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir)?;
    }
    let tmp = path.with_extension("json.tmp");
    let body = serde_json::to_string_pretty(&serde_json::Value::Object(cfg.clone()))?;
    std::fs::write(&tmp, body)?;
    std::fs::rename(&tmp, path)
}

fn port_is_free(port: u16) -> bool {
    TcpListener::bind(("127.0.0.1", port)).is_ok()
}

/// preferred 可用就用；被佔往上找 PORT_SCAN_SPAN 個；都不行才讓 OS 配一個。
fn pick_port(preferred: u16) -> u16 {
    let last = preferred.saturating_add(PORT_SCAN_SPAN);
    if let Some(p) = (preferred..=last).find(|p| port_is_free(*p)) {
        return p;
    }
    TcpListener::bind("127.0.0.1:0")
        .and_then(|l| l.local_addr())
        .map(|a| a.port())
        .unwrap_or(preferred)
}

/// 固定埠：WebView2 的 localStorage／IndexedDB 跟著 origin（含埠）走，
/// 以前每次啟動隨機埠，色調、對話、欄寬每次重開都歸零。
/// 現在 config.json 的 desktop_port（預設 8710）優先，被佔往上找，找到的寫回去，
/// 下次就直接用同一個——origin 穩定。
fn resolve_port(app: &AppHandle) -> u16 {
    let path = config_file(app);
    let cfg = path.as_deref().and_then(read_config);
    let preferred = cfg
        .as_ref()
        .and_then(|c| c.get("desktop_port"))
        .and_then(|v| v.as_u64())
        .filter(|p| (1024..=65535).contains(p))
        .map(|p| p as u16)
        .unwrap_or(DEFAULT_PORT);
    let port = pick_port(preferred);
    if let (Some(path), Some(mut cfg)) = (path, cfg) {
        let stored = cfg.get("desktop_port").and_then(|v| v.as_u64());
        if stored != Some(u64::from(port)) {
            cfg.insert("desktop_port".into(), serde_json::Value::from(port));
            if let Err(e) = write_config(&path, &cfg) {
                eprintln!("[distil] desktop_port 寫回 config.json 失敗：{e}");
            }
        }
    }
    port
}

// ── 後端進程 ─────────────────────────────────────────────────────────────────

/// 極簡 HTTP GET /health：不拉 reqwest 依賴，每 400ms 試一次。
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

/// 有設同步資料夾才需要在關閉前等後端寫一份。
fn sync_enabled(app: &AppHandle) -> bool {
    config_file(app)
        .as_deref()
        .and_then(read_config)
        .and_then(|c| c.get("sync_folder").and_then(|v| v.as_str()).map(|s| !s.trim().is_empty()))
        .unwrap_or(false)
}

/// 請後端立即同步，等它回應（沒有改過的話一兩秒就回來）。失敗就算了，不能擋住關閉。
fn sync_before_exit(app: &AppHandle) {
    let Some(port) = app.try_state::<BackendPort>().map(|p| p.0) else { return };
    let Ok(mut s) = TcpStream::connect(("127.0.0.1", port)) else { return };
    let _ = s.set_read_timeout(Some(SYNC_ON_CLOSE_TIMEOUT));
    let req = format!(
        "POST /api/v1/sync/now HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\nContent-Length: 0\r\n\r\n"
    );
    if s.write_all(req.as_bytes()).is_ok() {
        let _ = s.read_to_string(&mut String::new());
    }
}

/// 後端執行檔位置：resources/backend/（onedir 內容直接進來）或
/// resources/backend/ainote-backend/（整個資料夾被複製進來）都找得到。
fn backend_exe(resource_dir: &Path) -> Option<PathBuf> {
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

fn spawn_backend(exe: &Path, port: u16) -> std::io::Result<Child> {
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

// ── 文字大小跟系統（Windows）────────────────────────────────────────────────

/// Windows「設定 → 協助工具 → 文字大小」：UISettings.TextScaleFactor 讀的就是這個
/// 登錄值（100–225，百分比）。走 registry 不拉 windows crate，省一大包編譯。
/// Mac 沒有對應的系統文字縮放，回 1.0 略過。
#[cfg(windows)]
fn system_text_scale() -> f64 {
    use winreg::enums::HKEY_CURRENT_USER;
    use winreg::RegKey;
    RegKey::predef(HKEY_CURRENT_USER)
        .open_subkey("Software\\Microsoft\\Accessibility")
        .and_then(|key| key.get_value::<u32, _>("TextScaleFactor"))
        .map(|pct| f64::from(pct.clamp(100, 225)) / 100.0)
        .unwrap_or(1.0)
}

#[cfg(not(windows))]
fn system_text_scale() -> f64 {
    1.0
}

/// 套到整個 WebView 的 zoom：前端大半文字用 Tailwind 的 px 類別，光改 html font-size 動不了，
/// zoom 才能讓系統「文字大小」真的生效。同時把倍率寫進 CSS 變數，之後 tokens 改 rem 時
/// 可以改成只放大文字。Ctrl+加減已關掉，不會跟使用者手動縮放疊兩套。
fn apply_text_scale(win: &WebviewWindow) {
    #[allow(unused_mut)]
    let mut scale = system_text_scale();
    // 開發用：debug build 設 SUNJI_TEXT_SCALE=1.25 模擬系統文字大小，不必真的去改協助工具設定
    #[cfg(debug_assertions)]
    if let Some(v) = std::env::var("SUNJI_TEXT_SCALE").ok().and_then(|v| v.parse::<f64>().ok()) {
        scale = v.clamp(1.0, 2.25);
    }
    let _ = win.set_zoom(scale);
    let _ = win.eval(&format!(
        "document.documentElement.style.setProperty('--sys-text-scale','{scale}')"
    ));
}

// ── 主視窗 ───────────────────────────────────────────────────────────────────

/// 記住的位置不在任何螢幕上（拔掉外接螢幕）就拉回置中。
/// window-state 外掛本身遇到「存的螢幕不存在」會不還原位置，這裡再補一道：
/// 標題列（上緣 48 px）至少要有一部分落在某個螢幕的工作區，否則抓不到視窗。
fn ensure_on_screen(win: &WebviewWindow) {
    let (Ok(pos), Ok(size), Ok(monitors)) =
        (win.outer_position(), win.outer_size(), win.available_monitors())
    else {
        return;
    };
    if monitors.is_empty() {
        return;
    }
    let on_screen = monitors.iter().any(|m| {
        let area = m.work_area();
        let (mx, my) = (area.position.x, area.position.y);
        let (mw, mh) = (area.size.width as i32, area.size.height as i32);
        let title_bottom = pos.y + 48;
        pos.x < mx + mw && pos.x + size.width as i32 > mx && pos.y < my + mh && title_bottom > my
    });
    if !on_screen {
        let _ = win.center();
    }
}

/// 頁面載完才亮：先套文字縮放，再 show，最後關 splash。重複呼叫安全。
fn reveal_main(win: &WebviewWindow) {
    apply_text_scale(win);
    if !win.is_visible().unwrap_or(true) {
        ensure_on_screen(win);
        let _ = win.show();
        let _ = win.set_focus();
    }
    if let Some(splash) = win.app_handle().get_webview_window("splash") {
        let _ = splash.close();
    }
}

fn open_main_window(handle: &AppHandle, url: tauri::Url) -> tauri::Result<WebviewWindow> {
    let win = tauri::WebviewWindowBuilder::new(handle, "main", tauri::WebviewUrl::External(url))
        .title("筍記")
        .inner_size(1360.0, 880.0)
        .min_inner_size(480.0, 560.0)
        .center()
        // 先藏著：WebView2 建好到第一次繪製之間是一片白，夜筍使用者會先被閃一下
        .visible(false)
        // Ctrl+加減、Ctrl+滾輪縮放整個介面關掉：文字大小已跟系統，不疊兩套縮放
        .zoom_hotkeys_enabled(false)
        // Windows 上 Tauri 自己的拖放處理器會先接走 OLE 拖放，HTML5 的 drop 事件收不到
        // files（Tauri 原始碼註解明講：要用 HTML5 拖放就得關掉它）。前端（Capture、
        // ImportPanel）只寫 HTML5 drop，所以關掉。2026-11-01 沒能在自動化環境裡做真的
        // OS 拖檔（檔案總管不給拖），待多米在發行版實機拖一次。
        .disable_drag_drop_handler()
        .on_page_load(|win, payload| {
            if let PageLoadEvent::Finished = payload.event() {
                reveal_main(&win);
            }
        })
        .build()?;

    // 保險絲：前端 JS 炸掉、Finished 永遠不來時，也不能讓使用者面對一個沒視窗的 app
    let fallback = win.clone();
    std::thread::spawn(move || {
        std::thread::sleep(REVEAL_FALLBACK);
        reveal_main(&fallback);
    });
    Ok(win)
}

fn main() {
    tauri::Builder::default()
        // 防雙開：首次啟動等防毒掃描 10-30 秒，使用者常不耐煩再點一次圖示 →
        // 兩個後端各自選埠同時跑 worker，搶同一顆 SQLite、雙倍燒額度。
        // 第二個實例不啟動，改聚焦既有視窗。必須註冊在最前面。
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            for label in ["main", "splash"] {
                if let Some(win) = app.get_webview_window(label) {
                    // 剛關掉、還在背景寫同步檔時又打開：取消結束，把原本的視窗叫回來
                    CLOSING.store(false, Ordering::SeqCst);
                    let _ = win.show();
                    let _ = win.unminimize();
                    let _ = win.set_focus();
                    break;
                }
            }
        }))
        // 視窗位置、大小、最大化記憶（存在 app config 目錄的 .window-state.json）。
        // 不記 VISIBLE：顯示時機由 reveal_main 控制。splash 固定置中，不記。
        .plugin(
            tauri_plugin_window_state::Builder::new()
                .with_state_flags(StateFlags::SIZE | StateFlags::POSITION | StateFlags::MAXIMIZED)
                .with_denylist(&["splash"])
                .build(),
        )
        .setup(|app| {
            let handle = app.handle().clone();
            let resource_dir = app.path().resource_dir().expect("找不到資源目錄");

            std::thread::spawn(move || {
                // 開發用：debug build 設 SUNJI_DEV_URL（例如 http://localhost:3200）
                // 就不 spawn 後端，直接把殼開到跑著的 dev server 上，驗殼層行為不用先打包。
                #[cfg(debug_assertions)]
                if let Ok(dev_url) = std::env::var("SUNJI_DEV_URL") {
                    if let Ok(url) = dev_url.parse::<tauri::Url>() {
                        eprintln!("[distil] dev 模式：不啟動後端，主視窗指向 {url}");
                        if open_main_window(&handle, url).is_err() {
                            show_error_and_exit(&handle, "無法建立主視窗。");
                        }
                        return;
                    }
                }

                let Some(exe) = backend_exe(&resource_dir) else {
                    show_error_and_exit(&handle, "安裝不完整：找不到後端程式（backend/ainote-backend）。請重新安裝。");
                    return;
                };
                let port = resolve_port(&handle);
                let child = match spawn_backend(&exe, port) {
                    Ok(c) => c,
                    Err(e) => {
                        show_error_and_exit(&handle, &format!("後端啟動失敗：{e}"));
                        return;
                    }
                };
                handle.manage(BackendChild(Mutex::new(Some(child))));
                handle.manage(BackendPort(port));

                if !wait_health(port, Duration::from_secs(90)) {
                    kill_backend(&handle);
                    show_error_and_exit(&handle, "後端在 90 秒內沒有就緒。防毒軟體可能正在掃描，請再開一次；持續失敗請聯絡開發者。");
                    return;
                }

                let url: tauri::Url = format!("http://127.0.0.1:{port}/").parse().unwrap();
                if open_main_window(&handle, url).is_err() {
                    kill_backend(&handle);
                    show_error_and_exit(&handle, "無法建立主視窗。");
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() != "main" {
                return;
            }
            match event {
                // 有開同步：先把視窗藏起來，背景寫完同步檔再真的結束
                WindowEvent::CloseRequested { api, .. } if sync_enabled(window.app_handle()) => {
                    api.prevent_close();
                    let _ = window.hide();
                    if !CLOSING.swap(true, Ordering::SeqCst) {
                        let app = window.app_handle().clone();
                        std::thread::spawn(move || {
                            sync_before_exit(&app);
                            if CLOSING.load(Ordering::SeqCst) {
                                app.exit(0);
                            }
                        });
                    }
                }
                WindowEvent::Destroyed => kill_backend(window.app_handle()),
                // 使用者在系統設定改了文字大小再切回來：重讀一次
                WindowEvent::Focused(true) => {
                    if let Some(win) = window.app_handle().get_webview_window("main") {
                        apply_text_scale(&win);
                    }
                }
                _ => {}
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
