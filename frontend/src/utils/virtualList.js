/**
 * 定高虚拟列表窗口计算。
 *
 * 返回需要渲染的半开区间 [start, end) 以及上下占位高度。纯函数便于
 * 用 50,000 行样本做确定性测试，不依赖 DOM 布局。
 */
export function virtualWindow(total, scrollTop = 0, viewportHeight = 0,
                              rowHeight = 36, overscan = 10) {
  const count = Math.max(0, Math.floor(Number(total) || 0))
  const height = Math.max(1, Number(rowHeight) || 1)
  const visible = Math.max(0, Number(viewportHeight) || 0)
  const top = Math.max(0, Math.min(Number(scrollTop) || 0,
    Math.max(0, count * height - visible)))
  const firstVisible = Math.floor(top / height)
  const lastVisible = Math.min(count, Math.ceil((top + visible) / height))
  const start = Math.max(0, firstVisible - overscan)
  const end = Math.min(count, lastVisible + overscan)
  return {
    start,
    end,
    top: start * height,
    bottom: Math.max(0, (count - end) * height),
    totalHeight: count * height,
    rendered: Math.max(0, end - start),
    firstVisible,
    lastVisible
  }
}

export function scrollTopForIndex(index, scrollTop, viewportHeight,
                                  rowHeight = 36) {
  const top = Math.max(0, Number(index) || 0) * rowHeight
  const view = Math.max(0, Number(viewportHeight) || 0)
  const current = Math.max(0, Number(scrollTop) || 0)
  if (top < current) return top
  if (top + rowHeight > current + view) {
    return Math.max(0, top + rowHeight - view)
  }
  return current
}