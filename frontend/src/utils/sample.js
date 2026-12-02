/**
 * 示例抓包一键试跑（WinUI 3 路线 c：首跑向导与工作台共用）。
 *
 * 从 WorkbenchView.loadSample 抽出：fetch 示例包 → 上传 → 分析 → 返回 task_id；
 * 导航与刷新由调用方做（工作台跳任务页，向导同样）。只抽取、不复制两份上传逻辑。
 */
import { api } from '../api/client'

export async function startSampleAnalysis() {
  const response = await fetch('/samples/gb28181-demo.pcap')
  if (!response.ok) throw new Error('示例抓包暂时无法读取。')
  const file = new File([await response.blob()], 'gb28181-demo.pcap')
  const res = await api.upload(file)
  try {
    await api.analyze(res.task_id)
  } catch (error) {
    // 分析失败时任务已建好：把 task_id 挂在错误上，调用方可按
    // “已建任务、分析未启动”处理（工作台的 startFailure 横幅）。
    error.taskId = res.task_id
    throw error
  }
  return res.task_id
}
