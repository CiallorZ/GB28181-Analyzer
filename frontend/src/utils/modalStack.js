/**
 * Modal layering for Escape handling.
 *
 * Overlays register a close callback while they are open. The global shortcut
 * layer closes only the top-most entry, so a confirmation dialog opened from
 * the AI drawer closes first and the drawer stays open.
 */
const stack = []

export function registerModal(close) {
  const entry = { close }
  stack.push(entry)
  return () => {
    const index = stack.indexOf(entry)
    if (index >= 0) stack.splice(index, 1)
  }
}

export function closeTopModal() {
  // Pop before closing so a second Escape cannot re-trigger the same layer
  // while its component is still finishing the leave transition.
  const entry = stack.pop()
  if (!entry) return false
  entry.close()
  return true
}

export function isModalOpen() {
  return stack.length > 0
}