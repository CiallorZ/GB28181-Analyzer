// R6 图标：把 desktop/icons/icon.ico 嵌进桌面壳 exe（GB28181-Analyzer.exe），
// 资源管理器/开始菜单/安装器快捷方式不再显示未知图标。
//
// 平台判断只看目标（CARGO_CFG_WINDOWS），不看宿主：
//   - Linux/macOS 机上 cargo check：目标不是 Windows，直接跳过，winres 不跑；
//   - Windows 机上 cargo check --target x86_64-unknown-linux-gnu（ci.yml 有这一步）：
//     宿主是 Windows、目标是 Linux，同样跳过——winres 的 rc 编译在非 Windows
//     目标上会直接失败，所以不能用 cfg!(windows)（宿主）判断。
// winres 是无条件 [build-dependencies]（见 Cargo.toml 注释）：target 限定的
// 构建依赖按目标解析，Linux 机上 build.rs 编译时就找不到 winres（E0433）。
fn main() {
    if std::env::var_os("CARGO_CFG_WINDOWS").is_some() {
        let icon = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("icons/icon.ico");
        let mut res = winres::WindowsResource::new();
        res.set_icon(icon.to_str().expect("icon path is not valid UTF-8"));
        res.compile().expect("failed to embed the application icon");
        // 图标换了要触发重编：winres 自己不发这条 rerun-if-changed。
        println!("cargo:rerun-if-changed=icons/icon.ico");
    }
}
