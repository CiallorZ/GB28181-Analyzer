/** 跨抓包候选配对的前端状态辅助（与后端 /comparisons/candidates 对应）。 */

export function candidateKey(item) {
  return `${item?.session_a?.id}:${item?.session_b?.id}`
}

export function isSelected(selected, item) {
  return Array.isArray(selected) && selected.includes(candidateKey(item))
}

export function toggleSelected(selected, item) {
  const key = candidateKey(item)
  const list = Array.isArray(selected) ? [...selected] : []
  const index = list.indexOf(key)
  if (index >= 0) list.splice(index, 1)
  else list.push(key)
  return list
}

export function confirmedPairs(selected, items) {
  const chosen = new Set(selected || [])
  return (items || [])
    .filter(item => chosen.has(candidateKey(item)))
    .map(item => ({
      session_a_id: item.session_a.id,
      session_b_id: item.session_b.id,
      confidence: item.confidence
    }))
}

export function confidenceLabel(value) {
  return { high: '高', medium: '中', low: '低' }[value] || '待定'
}

export function timeDeltaText(value) {
  if (value == null) return ''
  return value === 0 ? '时间窗重叠' : `相邻 ${Number(value).toFixed(3)} 秒`
}