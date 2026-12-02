import { mount, signal, Text, View, WebView } from "nsh";
import { AlertDialog, TitleBar } from "nsh/base";
import { Application, Window } from "nsh/desktop";
import { origin } from "./engine";

function Workspace() {
  const failed = signal(false);
  const loaded = signal(false);
  const busy = signal(false);
  const installing = signal(false);
  let confirming = false;

  async function requestClose() {
    if (confirming) return;
    if (installing()) {
      confirming = true;
      try {
        await AlertDialog.show({
          title: "正在安装分析工具",
          description: "请完成 Windows 安装提示，等待工具状态刷新后再退出。",
          actions: [{ id: "stay", label: "返回设置", role: "cancel" }],
        });
      } finally {
        confirming = false;
      }
      return;
    }
    if (busy()) {
      confirming = true;
      try {
        const answer = await AlertDialog.show({
          title: "分析任务仍在运行",
          // C-07：关窗确认补一句下一步（导出未完成也会中断）。
          description: "现在退出会中断本机分析。导出未完成也会中断；如需保留结果，请先点“继续分析”等它完成。",
          actions: [
            { id: "stay", label: "继续分析", role: "cancel" },
            { id: "exit", label: "退出工作台", role: "destructive" },
          ],
        });
        if (answer.action !== "exit") return;
      } finally {
        confirming = false;
      }
    }
    Application.quit();
  }

  function receive({ data }: { data: string }) {
    if (data === "workspace-ready") loaded.set(true);
    if (data === "analysis-busy") busy.set(true);
    if (data === "analysis-idle") busy.set(false);
    if (data === "install-busy") installing.set(true);
    if (data === "install-idle") installing.set(false);
  }

  Application.on("quitRequest", requestClose);
  return <Window id="main" title={loaded() ? "GB28181 Analyzer · 视联网分析工作台" : "GB28181 Analyzer · 正在连接"}
                 titleBar={{ style: "hidden" }} closeOnPress={false} onClosePress={requestClose}>
    // C-01/C-02：标题栏去深红，改 Fluent 中性面（与内容同底），高 32px、
    // 左右 12px、标题 12px；颜色只用本文件已有的 bg-background /
    // text-foreground token，不引入未核实的 nsh token。深浅跟随须
    // Windows 实机验证（nsh 主题感知方式未确认，见发布检查单）。
    <View class="flex-1 bg-background">
      <TitleBar class="flex-row items-center gap-2 bg-background px-3 h-8">
        <Text class="text-xs font-bold text-foreground">GB28181</Text>
        <Text class="text-xs text-foreground">视联网诊断工作台</Text>
      </TitleBar>
      {failed() ? <View class="flex-1 justify-center items-center gap-4">
        <Text class="text-lg text-foreground">无法打开本机分析工作台</Text>
        <Text class="text-foreground">分析服务没有响应，可能是服务启动失败或 WebView2 Runtime 缺失。</Text>
        <Text class="text-sm text-foreground">运行日志：%LOCALAPPDATA%\GB28181 Analyzer\logs\analyzer.log</Text>
        <View role="button" class="rounded-lg bg-red-700 px-5 py-2 active:opacity-75" onPress={() => failed.set(false)}>
          <Text class="text-white">重新连接</Text>
        </View>
      </View> : <WebView testID={loaded() ? "workspace-loaded" : "workspace-loading"}
                        class="flex-1" src={origin} allowOrigin={origin} onMessage={receive}
                        onError={() => { loaded.set(false); failed.set(true); }} />}
    </View>
  </Window>;
}

mount(Workspace);
