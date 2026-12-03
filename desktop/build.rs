// R6 图标：把 desktop/icons/icon.ico 嵌进桌面壳 exe（GB28181-Analyzer.exe）。
//
// 为什么不用 winres（2026-12-03 在 Linux 上交叉编 Windows 版实测的结论）：
// winres 把资源编成静态库 libresource.a，再靠 cargo:rustc-link-lib
//（-l static=resource）链接；但 Cargo 只把构建脚本的 link-lib 指令传给
// lib 目标（gb28181_scan），不传给 bin 目标（gb28181-desktop.exe）；
// 而链接器从静态库里只取能解析未定义符号的成员，资源对象不定义任何符号，
// 于是连 DLL 里也被丢掉——CI 两次运行都倒在 smoke 的图标断言上。
// embed-resource 改为把编译好的资源对象直接以 cargo:rustc-link-arg
// 交给链接器，直传的对象文件一定会被链入。
//
// 平台判断只看目标（CARGO_CFG_WINDOWS），不看宿主：
//   - Linux/macOS 机上 cargo check：目标不是 Windows，直接跳过；
//   - Windows 机上 cargo check --target x86_64-unknown-linux-gnu（ci.yml 有这一步）：
//     宿主是 Windows、目标是 Linux，同样跳过。
// embed-resource 本身是纯 Rust，各平台都能编译，所以 build-dependencies
// 不用 target 限定（target 限定的构建依赖按目标解析，Linux 机上
// build.rs 编译时就找不到它，见 winres 时代的 E0433 教训）。
fn main() {
    if std::env::var_os("CARGO_CFG_WINDOWS").is_some() {
        // 版本号只取 Cargo.toml 的 [package] version（单点来源），
        // 在构建时生成 .rc，避免版本号在 .rc 里再写一份。
        let version = env!("CARGO_PKG_VERSION");
        let mut parts = version.split('.').map(|s| s.parse::<u16>().unwrap_or(0));
        let (major, minor, patch) = (
            parts.next().unwrap_or(0),
            parts.next().unwrap_or(0),
            parts.next().unwrap_or(0),
        );
        let icon = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("icons/icon.ico");
        // .rc 文件里的引号字符串把反斜杠当转义符：Windows 绝对路径
        // D:\a\... 里的 \a 会被当成响铃转义，rc.exe 就会报 RC2135 找不到文件
        //（PR #28 的 CI 就是这么倒的）。winres 的 escape_string 也是这么处理
        // 的：反斜杠写成双反斜杠。Linux/macOS 路径没有反斜杠，不受影响。
        let icon = icon
            .to_str()
            .expect("icon path is not valid UTF-8")
            .replace('\\', "\\\\");
        let rc = format!(
            "#pragma code_page(65001)\n\
             1 VERSIONINFO\n\
             FILEVERSION {major}, {minor}, {patch}, 0\n\
             PRODUCTVERSION {major}, {minor}, {patch}, 0\n\
             FILEFLAGSMASK 0x3f\n\
             FILEFLAGS 0x0\n\
             FILEOS 0x40004\n\
             FILETYPE 0x1\n\
             FILESUBTYPE 0x0\n\
             {{\n\
             BLOCK \"StringFileInfo\"\n\
             {{\n\
             BLOCK \"000004b0\"\n\
             {{\n\
             VALUE \"FileVersion\", \"{version}\"\n\
             VALUE \"ProductName\", \"gb28181-desktop\"\n\
             VALUE \"FileDescription\", \"gb28181-desktop\"\n\
             VALUE \"ProductVersion\", \"{version}\"\n\
             }}\n\
             }}\n\
             BLOCK \"VarFileInfo\" {{\n\
             VALUE \"Translation\", 0x0, 0x04b0\n\
             }}\n\
             }}\n\
             1 ICON \"{icon}\"\n",
        );
        let out_dir = std::env::var("OUT_DIR").expect("OUT_DIR is not set");
        let rc_path = std::path::Path::new(&out_dir).join("icon.rc");
        std::fs::write(&rc_path, rc).expect("failed to write generated icon.rc");
        embed_resource::compile(&rc_path, embed_resource::NONE)
            .manifest_optional()
            .unwrap();
        // 图标换了要触发重编：embed-resource 不自动发这条 rerun-if-changed。
        println!("cargo:rerun-if-changed=icons/icon.ico");
    }
}
