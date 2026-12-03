// GB/T 28181-2016 §9.2.2.1 客户端主动发起的实时视音频点播，端到端简化示意。
//
// 只保留媒体流接收者（平台）与媒体流发送者（设备）之间可见的关键消息；
// 标准里 SIP 服务器与媒体服务器之间的三方呼叫控制中转（§9.2.2.1 信令 2–7，
// 含媒体服务器的 INVITE / 200 OK / ACK）在此略去，不画成端到端消息。
// 180 Ringing 在点播里常不出现（设备常直接回 200 OK），标为可选。
// 本表只描述规范流程，不读取、不推断任何抓包结论。
export const PLAYBACK_SOURCE = 'GB/T 28181-2016 §9.2.2.1（实时视音频点播，客户端主动发起）'

export const PLAYBACK_PHASES = [
  {
    label: 'INVITE', from: 'platform', to: 'device', state: '呼叫建立中',
    fields: 'Subject：视频源 ID、媒体流序列号；SDP s=Play，c=平台媒体接收地址，m=video RTP/AVP，a=recvonly，y=SSRC',
    detail: '平台发起点播：携带 SDP Offer，告诉设备把媒体发到哪个地址、用什么格式。'
  },
  {
    label: '100 Trying', from: 'device', to: 'platform', state: '临时响应 · 处理中',
    fields: '临时响应 1xx：只表示请求已收到、正在处理，不携带 SDP',
    detail: '设备已收到 INVITE，正在处理；会话尚未建立。'
  },
  {
    label: '180 Ringing', from: 'device', to: 'platform', state: '临时响应 · 振铃中', optional: true,
    fields: '临时响应 1xx：可选；点播里设备常直接回 200 OK，本步可能不出现',
    detail: '设备振铃提示；点播场景下可选，抓包里没有也不代表异常。'
  },
  {
    label: '200 OK', from: 'device', to: 'platform', state: '已应答 · 待 ACK 确认',
    fields: 'SDP Answer：c=设备媒体发送地址，m=video，a=sendonly，y=SSRC（与 INVITE 的 SSRC 对应）',
    detail: '设备接受点播，返回协商后的媒体参数；此时会话尚未建立。'
  },
  {
    label: 'ACK', from: 'platform', to: 'device', state: '会话已建立',
    fields: '确认最终响应：INVITE 会话至此建立，媒体通道可以开始',
    detail: '平台确认 200 OK，会话建立完成。'
  },
  {
    label: 'RTP / PS', from: 'device', to: 'platform', state: '媒体传输中',
    fields: 'RTP/RTCP（RFC 3550）：PS 封装视频流，发往 INVITE SDP 协商的地址与端口，SSRC=y',
    detail: '设备按协商地址发送 PS 封装的 RTP 媒体流；信令通道至此只负责保活与控制。'
  },
  {
    label: 'BYE', from: 'platform', to: 'device', state: '会话终止中',
    fields: '任一方可发起；§9.2.2.1 里由媒体流接收者先发 BYE 断开会话',
    detail: '平台结束点播，请求断开会话。'
  },
  {
    label: '200 OK', from: 'device', to: 'platform', state: '会话已终止',
    fields: 'BYE 的最终响应：会话断开，媒体流随之停止',
    detail: '设备确认 BYE，会话终止，媒体停止。'
  }
]

const ENDPOINT_LABEL = { platform: '平台', device: '设备' }

export function phaseDirectionLabel(phase) {
  return `${ENDPOINT_LABEL[phase.from] || phase.from} → ${ENDPOINT_LABEL[phase.to] || phase.to}`
}
