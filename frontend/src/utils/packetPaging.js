/** 报文号 → 服务端分页页码。

深链/跳转只拿到报文号，必须先把目标所在页加载进来，否则目标会被
插到当前页首部，J/K 仍按错误页的数据步进。筛选与时间选区会改变列表
成员，无法从报文号反推页码，此时返回 null，由调用方退化为单条定位。
*/

export function pageForPacketNumber(number, options = {}) {
  const value = Number(number)
  const total = Number(options.total) || 0
  const pageSize = Number(options.pageSize) || 0
  if (!Number.isInteger(value) || value < 1) return null
  if (options.filtered) return null
  if (!total || total <= pageSize || pageSize <= 0) return 1
  // 升序：报文号 ≈ 行号；倒序时服务端把整个列表反向。
  const index = options.descending ? total - value : value - 1
  if (index < 0 || index >= total) return null
  return Math.floor(index / pageSize) + 1
}