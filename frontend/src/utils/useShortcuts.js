import { onMounted, onUnmounted } from 'vue'
import { closeTopModal, isModalOpen } from './modalStack'
import { confirmDialogStack } from './confirmStack'

/** True when a keystroke should type text instead of triggering a shortcut. */
export function isEditableTarget(target) {
  if (!target) return false
  const tag = target.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true
  let node = target
  while (node && node.nodeType === 1) {
    if (node.isContentEditable) return true
    if (node.getAttribute?.('contenteditable') === 'true' || node.getAttribute?.('contenteditable') === '') return true
    node = node.parentElement
  }
  return Boolean(target.closest?.('[role="textbox"]'))
}

/** Visible rows of the active shortcut list, in document order. */
export function shortcutRows() {
  const lists = [...document.querySelectorAll('[data-shortcut-list]')]
    .filter((list) => list.getClientRects().length)
  if (!lists.length) return []
  const focused = document.activeElement?.closest?.('[data-shortcut-row]')
  let list = focused?.closest('[data-shortcut-list]') || null
  if (!list) {
    const active = document.querySelector(
      '[data-shortcut-row].active, [data-shortcut-row].on, [data-shortcut-row][aria-selected="true"]'
    )?.closest('[data-shortcut-list]')
    list = active || lists[0]
  }
  return [...list.querySelectorAll('[data-shortcut-row]')]
    .filter((row) => row.getClientRects().length)
}

/**
 * Move the roving row selection and let the view's click handler update its
 * detail pane. Returns false when the current page has no shortcut list.
 */
export function stepShortcutRow(delta) {
  const rows = shortcutRows()
  if (!rows.length) return false
  const focused = document.activeElement?.closest?.('[data-shortcut-row]')
  let index = focused ? rows.indexOf(focused) : -1
  if (index < 0) {
    const active = rows.findIndex((row) =>
      row.matches('.active, .on, [aria-selected="true"]'))
    index = active >= 0 ? active : (delta > 0 ? -1 : 0)
  }
  index = (index + delta + rows.length) % rows.length
  const row = rows[index]
  row.focus({ preventScroll: true })
  row.click?.()
  row.scrollIntoView?.({ block: 'nearest' })
  return true
}

/** Focus the current view's filter field (`/`). */
export function focusShortcutSearch() {
  const field = [...document.querySelectorAll('[data-shortcut-search]')]
    .find((element) => element.getClientRects().length)
  if (!field) return false
  field.focus()
  field.select?.()
  return true
}

function windowedListFor(target) {
  const insideWindowed = target?.closest?.(
    '[data-shortcut-list][data-shortcut-windowed]')
  if (insideWindowed) return insideWindowed
  // Focus is inside a non-windowed list: leave the generic row stepper alone.
  if (target?.closest?.('[data-shortcut-list]')) return null
  return document.querySelector('[data-shortcut-list][data-shortcut-windowed]')
}

/** 让视图自己移动大列表选中项（虚拟列表只有窗口内 DOM）。 */
export function stepWindowedRows(delta, target) {
  const list = windowedListFor(target)
  if (!list) return false
  window.dispatchEvent(new CustomEvent('workspace-shortcut-step', {
    detail: { delta, windowed: true }
  }))
  return true
}

const TAB_ROUTES = [
  'overview', 'sip', 'media', 'packets', 'compare'
]

export function useShortcuts({
  router,
  store,
  onToggleSidebar = () => {},
  onToggleHelp = () => {},
  isHelpOpen = () => false
} = {}) {
  function navigateTab(index) {
    const key = TAB_ROUTES[index]
    if (!key || !router) return
    const query = store?.currentTaskId ? { task: store.currentTaskId } : {}
    if (key === 'overview') {
      const target = store?.currentTaskId
        ? { name: 'task', params: { id: store.currentTaskId } }
        : { name: 'workbench' }
      router.push(target).catch(() => {})
      return
    }
    if (key === 'compare') {
      router.push({ name: 'compare' }).catch(() => {})
      return
    }
    router.push({ name: key, query }).catch(() => {})
  }

  function onKeydown(event) {
    // Escape always works, including inside inputs and dialogs. ConfirmDialog
    // owns its own stack and closes the top-most dialog first; only when no
    // confirmation is open does the global layer close the AI drawer/sheet.
    if (event.key === 'Escape') {
      if (confirmDialogStack.length) return
      if (closeTopModal()) { event.preventDefault(); event.stopPropagation() }
      return
    }
    // IME composition must never trigger navigation — including Ctrl combos.
    if (event.isComposing || event.key === 'Process' || event.keyCode === 229) return
    if (event.ctrlKey || event.metaKey) {
      if (isEditableTarget(event.target)) return
      if (!isModalOpen() && !confirmDialogStack.length && !event.altKey && !event.shiftKey && /^[1-5]$/.test(event.key)) {
        event.preventDefault()
        navigateTab(Number(event.key) - 1)
      }
      return
    }
    if (event.altKey) return
    // A typed character belongs to the field, not to a shortcut (Esc above is
    // the only exception).
    if (isEditableTarget(event.target)) return

    if (event.key === '?') {
      if ((!isModalOpen() && !confirmDialogStack.length) || isHelpOpen()) {
        event.preventDefault()
        onToggleHelp()
      }
      return
    }
    if (isModalOpen() || confirmDialogStack.length) return

    if (event.key === '[' || event.key === ']') {
      event.preventDefault()
      onToggleSidebar()
      return
    }
    if (event.key === '/') {
      if (focusShortcutSearch()) event.preventDefault()
      return
    }
    if (event.key === 'j' || event.key === 'J') {
      if (stepWindowedRows(1, event.target) || stepShortcutRow(1)) event.preventDefault()
      return
    }
    if (event.key === 'k' || event.key === 'K') {
      if (stepWindowedRows(-1, event.target) || stepShortcutRow(-1)) event.preventDefault()
      return
    }
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      // Only take over the arrow keys inside a list, so page scrolling and
      // native select controls keep working everywhere else.
      if (!event.target.closest?.('[data-shortcut-list]')) return
      const delta = event.key === 'ArrowDown' ? 1 : -1
      if (stepWindowedRows(delta, event.target) || stepShortcutRow(delta)) {
        event.preventDefault()
      }
      return
    }
    if (event.key === 'Enter') {
      const target = event.target
      if (target.closest?.('button, a, summary, [data-shortcut-native-enter]')) return
      const row = target.closest?.('[data-shortcut-row]')
      const ladder = target.closest?.('.ladder-scroll')
      if (!row && !ladder) return
      window.dispatchEvent(new CustomEvent('workspace-shortcut-enter', { detail: { row } }))
    }
  }

  onMounted(() => window.addEventListener('keydown', onKeydown))
  onUnmounted(() => window.removeEventListener('keydown', onKeydown))
  return { onKeydown }
}