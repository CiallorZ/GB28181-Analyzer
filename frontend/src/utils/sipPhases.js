export function inviteLatency(phases) {
  const invite = phases.find(p => p.label === 'INVITE')
  const response = phases.find(p => p.inviteResponse)
  if (!invite || !response || invite.t == null || response.t == null || response.t < invite.t) return null
  return +(response.t - invite.t).toFixed(3)
}

// 回放当前帧的会话状态：只看本条消息的方法 / 响应码与 CSeq，不推断整段
// 历史、不改任何分析结论。200 OK 须分清是回 INVITE 还是回 BYE。
export function dialogStateForMessage(m) {
  if (!m) return '信令进行中'
  if (m.is_request) {
    if (m.method === 'INVITE') return '呼叫建立中'
    if (m.method === 'ACK') return '会话已建立'
    if (m.method === 'BYE') return '会话终止中'
    if (m.method === 'CANCEL') return '呼叫已取消'
    return '信令进行中'
  }
  const code = Number(m.status_code)
  if (code === 100) return '临时响应 · 处理中'
  if (code === 180) return '临时响应 · 振铃中'
  if (code >= 100 && code < 200) return '临时响应 · 处理中'
  if (code >= 200 && code < 300) {
    return String(m.cseq || '').includes('BYE') ? '会话已终止' : '已应答 · 待 ACK 确认'
  }
  if (code >= 300 && code < 700) return '呼叫失败'
  return '信令进行中'
}
