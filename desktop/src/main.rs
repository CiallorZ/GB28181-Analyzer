#![windows_subsystem = "windows"]

// 桌面壳仅在 Windows 上运行；扫描库（lib.rs）保持跨平台。
// 非 Windows 目标给出可读提示，便于在 Linux/macOS 上做全仓构建检查。
#[cfg(not(target_os = "windows"))]
fn main() {
    eprintln!("GB28181 Analyzer 桌面壳仅支持 Windows x64。跨平台部分（分析引擎、Docker）请使用源码或 Docker 运行。");
}

#[cfg(target_os = "windows")]
fn main() {
    windows_shell::main();
}

#[cfg(target_os = "windows")]
mod windows_shell {
use std::{
    io::{self, BufRead, BufReader},
    mem::{size_of, zeroed},
    os::windows::{
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
        process::CommandExt,
    },
    process::{Command, Stdio},
    ptr,
    sync::mpsc,
    thread,
    time::Duration,
};

use windows_sys::Win32::{
    Foundation::{GetLastError, ERROR_ALREADY_EXISTS},
    System::{JobObjects::*, Threading::CreateMutexW},
    UI::WindowsAndMessaging::{MessageBoxW, MB_ICONERROR},
};

/// C-03：给启动错误打种类前缀，main() 据此决定是否追加 WebView2 提示；
/// 前缀不显示给用户，main() 会先剥掉。
///   ENGINE_TIMEOUT —— 引擎 45 秒未就绪；ALREADY_RUNNING —— 已有实例在运行；
///   SYSTEM —— 端口/Job Object 等系统错误（显示原文）。
/// 不带前缀的错误（如壳未正常退出）沿用旧口径，保留 WebView2 提示。
fn tagged(kind: &str, message: impl std::fmt::Display) -> Box<dyn std::error::Error> {
    format!("{kind}:{message}").into()
}

fn start() -> Result<(), Box<dyn std::error::Error>> {
    // W-01：单实例互斥体（与安装器 .iss 的 AppMutex 同名）。
    // 已有一个实例在跑时 CreateMutexW 报 ERROR_ALREADY_EXISTS，直接给
    // 友好提示退出，不再另起引擎抢数据目录锁。句柄在整个 start() 期间
    // 持有；已存在时提前返回，句柄随进程退出释放。
    let _single_instance = unsafe {
        let name: Vec<u16> = "GB28181AnalyzerSingleInstance\0"
            .encode_utf16()
            .collect();
        let handle = CreateMutexW(ptr::null(), 1, name.as_ptr());
        if handle.is_null() {
            return Err(tagged("SYSTEM", io::Error::last_os_error()));
        }
        if GetLastError() == ERROR_ALREADY_EXISTS {
            return Err(tagged(
                "ALREADY_RUNNING",
                "已有 GB28181 Analyzer 正在运行，请先关闭它再启动。",
            ));
        }
        OwnedHandle::from_raw_handle(handle)
    };
    let engine = std::env::current_exe()?
        .with_file_name("engine")
        .join("AnalyzerEngine.exe");
    // Closing our last job handle also terminates any active TShark/FFmpeg descendants.
    let job = unsafe {
        let handle = CreateJobObjectW(ptr::null(), ptr::null());
        if handle.is_null() {
            return Err(tagged("SYSTEM", io::Error::last_os_error()));
        }
        let job = OwnedHandle::from_raw_handle(handle);
        let mut info: JOBOBJECT_EXTENDED_LIMIT_INFORMATION = zeroed();
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
        if SetInformationJobObject(
            handle,
            JobObjectExtendedLimitInformation,
            &info as *const _ as _,
            size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
        ) == 0
        {
            return Err(tagged("SYSTEM", io::Error::last_os_error()));
        }
        job
    };
    let mut cmd = Command::new(engine);
    cmd.args(["--desktop-child", "--no-browser", "--port", "0"]);
    cmd.args(std::env::args_os().skip(1));
    let mut child = cmd
        .creation_flags(0x08000000)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| tagged("SYSTEM", e))?;
    if unsafe { AssignProcessToJobObject(job.as_raw_handle(), child.as_raw_handle()) } == 0 {
        let err = io::Error::last_os_error();
        let _ = child.kill();
        return Err(tagged("SYSTEM", err));
    }
    let stdout = child.stdout.take().unwrap();
    let (tx, rx) = mpsc::sync_channel(1);
    thread::spawn(move || {
        for line in BufReader::new(stdout).lines().map_while(Result::ok) {
            if let Some(port) = line
                .strip_prefix("DESKTOP_READY=")
                .and_then(|s| s.parse::<u16>().ok())
            {
                let _ = tx.send(port);
            }
        }
    });
    let port = rx.recv_timeout(Duration::from_secs(45)).map_err(|_| {
        tagged(
            "ENGINE_TIMEOUT",
            "分析服务启动超时（45 秒内未就绪），请检查数据目录是否可写。",
        )
    })?;
    let host = std::env::current_exe()?
        .with_file_name("shell")
        .join("AnalyzerShell.exe");
    let mut window = Command::new(&host)
        .current_dir(host.parent().unwrap())
        .env("GB28181_ENGINE_PORT", port.to_string())
        .spawn()
        .map_err(|e| tagged("SYSTEM", e))?;
    if unsafe { AssignProcessToJobObject(job.as_raw_handle(), window.as_raw_handle()) } == 0 {
        let error = io::Error::last_os_error();
        let _ = window.kill();
        return Err(tagged("SYSTEM", error));
    }
    let status = window.wait()?;
    drop(child.stdin.take());
    for _ in 0..30 {
        if child.try_wait()?.is_some() {
            break;
        }
        thread::sleep(Duration::from_millis(100));
    }
    drop(job);
    if !status.success() {
        return Err("Native Shell 未正常退出".into());
    }
    Ok(())
}

pub fn main() {
    if let Err(error) = start() {
        // C-03：按 tagged() 的种类前缀分因提示——超时/已有实例/系统错误
        // 不再一律追加 WebView2 提示；只有未分类的错误（如壳未正常退出）
        // 保留原提示。前缀本身不显示。
        let text = error.to_string();
        let (display, hint) = match text.split_once(':') {
            Some((kind, rest))
                if matches!(kind, "ENGINE_TIMEOUT" | "ALREADY_RUNNING" | "SYSTEM") =>
            {
                (rest.trim_start().to_string(), String::new())
            }
            _ => (
                text,
                "\n请确认已安装 Microsoft Edge WebView2 Runtime。".to_string(),
            ),
        };
        let msg: Vec<u16> = format!("{display}{hint}\0").encode_utf16().collect();
        let title: Vec<u16> = "GB28181 Analyzer\0".encode_utf16().collect();
        unsafe {
            MessageBoxW(ptr::null_mut(), msg.as_ptr(), title.as_ptr(), MB_ICONERROR);
        }
        std::process::exit(1);
    }
}
} // windows_shell
