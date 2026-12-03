/**
 * R3-P2-04：确认框单槽位守卫（S-09 的残留口子）。
 *
 * askConfirm 把 resolve 写进唯一的槽位；第二次并发调用若直接覆盖，
 * 第一次的 Promise 永远得不到 resolve，调用方 await 永久挂起。
 * 第二次调用直接按取消结算（返回已 resolve(false) 的 Promise），
 * 第一次的槽位不受影响，仍由用户操作或 onError 结算。
 */
export function createConfirmSlot() {
  let pending = null
  return {
    /** 是否已有待结算的确认。 */
    get hasPending() { return pending !== null },
    /** 新确认：无待结算时返回一个待用户结算的 Promise；已有待结算时直接按取消结算。 */
    ask() {
      if (pending) return Promise.resolve(false)
      return new Promise((resolve) => { pending = resolve })
    },
    /** 按给定结果结算待确认的 Promise（无待结算时为空操作）。 */
    settle(ok) {
      pending?.(ok)
      pending = null
    }
  }
}
