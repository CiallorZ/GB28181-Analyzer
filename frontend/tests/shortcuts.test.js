/** @vitest-environment jsdom */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h } from 'vue'
import { closeTopModal, registerModal } from '../src/utils/modalStack'
import { confirmDialogStack } from '../src/utils/confirmStack'
import {
  focusShortcutSearch, isEditableTarget, stepShortcutRow, useShortcuts
} from '../src/utils/useShortcuts'

let host

beforeEach(() => {
  host = document.createElement('div')
  document.body.appendChild(host)
  // jsdom has no layout; make visibility checks deterministic for list helpers.
  vi.spyOn(Element.prototype, 'getClientRects').mockReturnValue([{ width: 10, height: 10 }])
})

afterEach(() => {
  host?.remove()
  host = null
  vi.restoreAllMocks()
})

describe('shortcut helpers', () => {
  it('recognises text-entry targets', () => {
    expect(isEditableTarget({ tagName: 'INPUT' })).toBe(true)
    expect(isEditableTarget({ tagName: 'TEXTAREA' })).toBe(true)
    expect(isEditableTarget({ tagName: 'SELECT' })).toBe(true)
    const editable = document.createElement('div')
    editable.setAttribute('contenteditable', 'true')
    const child = document.createElement('span')
    editable.appendChild(child)
    expect(isEditableTarget(child)).toBe(true)
    expect(isEditableTarget(document.createElement('button'))).toBe(false)
  })

  it('steps through a visible row list and clicks the next row', () => {
    host.innerHTML = `
      <div data-shortcut-list>
        <div data-shortcut-row class="active" tabindex="0">a</div>
        <div data-shortcut-row tabindex="0">b</div>
        <div data-shortcut-row tabindex="0">c</div>
      </div>`
    const clicks = []
    host.querySelectorAll('[data-shortcut-row]').forEach((row) => {
      row.addEventListener('click', () => clicks.push(row.textContent))
    })
    expect(stepShortcutRow(1)).toBe(true)
    expect(clicks.at(-1)).toBe('b')
    expect(document.activeElement.textContent).toBe('b')
    expect(stepShortcutRow(-1)).toBe(true)
    expect(clicks.at(-1)).toBe('a')
  })

  it('focuses the first visible search field', () => {
    host.innerHTML = '<input data-shortcut-search value="abc">'
    expect(focusShortcutSearch()).toBe(true)
    expect(document.activeElement).toBe(host.querySelector('input'))
  })
})

describe('modal stack', () => {
  it('closes only the top-most layer', () => {
    const order = []
    const removeOuter = registerModal(() => order.push('outer'))
    const removeInner = registerModal(() => order.push('inner'))
    expect(closeTopModal()).toBe(true)
    expect(closeTopModal()).toBe(true)
    expect(closeTopModal()).toBe(false)
    expect(order).toEqual(['inner', 'outer'])
    removeInner()
    removeOuter()
  })
})

describe('useShortcuts wiring', () => {
  function mountComposable(options) {
    const Comp = defineComponent({
      setup() {
        useShortcuts(options)
        return () => h('div')
      }
    })
    const app = createApp(Comp)
    app.mount(host)
    return app
  }

  it('Escape closes the top modal before anything else', async () => {
    const mode = { open: false }
    const app = mountComposable({
      router: { push: vi.fn(() => Promise.resolve()) },
      store: { currentTaskId: 1 },
      isHelpOpen: () => mode.open
    })
    const closed = vi.fn()
    const remove = registerModal(closed)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(closed).toHaveBeenCalledTimes(1)
    remove()
    app.unmount()
  })

  it('leaves Escape to an open confirmation dialog', async () => {
    const app = mountComposable({
      router: { push: vi.fn(() => Promise.resolve()) },
      store: { currentTaskId: 1 }
    })
    const closed = vi.fn()
    const remove = registerModal(closed)
    const token = {}
    confirmDialogStack.push(token)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    expect(closed).not.toHaveBeenCalled()
    confirmDialogStack.pop()
    remove()
    app.unmount()
  })

  it('ignores single-key shortcuts while typing', async () => {
    const toggleSidebar = vi.fn()
    const toggleHelp = vi.fn()
    const app = mountComposable({
      router: { push: vi.fn(() => Promise.resolve()) },
      store: { currentTaskId: 1 },
      onToggleSidebar: toggleSidebar,
      onToggleHelp: toggleHelp
    })
    const input = document.createElement('input')
    document.body.appendChild(input)
    input.focus()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: '[', bubbles: true }))
    expect(toggleSidebar).not.toHaveBeenCalled()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: '?', bubbles: true }))
    expect(toggleHelp).not.toHaveBeenCalled()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'j', bubbles: true }))
    input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    input.remove()
    app.unmount()
  })

  it('does not route Ctrl+1-5 from inputs, selects or IME composition', async () => {
    const push = vi.fn(() => Promise.resolve())
    const app = mountComposable({ router: { push }, store: { currentTaskId: 7 } })
    const input = document.createElement('input')
    const select = document.createElement('select')
    document.body.append(input, select)
    input.focus()
    input.dispatchEvent(new KeyboardEvent('keydown', { key: '1', ctrlKey: true, bubbles: true }))
    select.dispatchEvent(new KeyboardEvent('keydown', { key: '2', ctrlKey: true, bubbles: true }))
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '3', ctrlKey: true, isComposing: true, bubbles: true }))
    expect(push).not.toHaveBeenCalled()
    input.remove(); select.remove()
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '2', ctrlKey: true, bubbles: true }))
    expect(push).toHaveBeenCalledWith({ name: 'sip', query: { task: 7 } })
    app.unmount()
  })

  it('toggles the sidebar outside inputs and routes Ctrl+2 to SIP', async () => {
    const push = vi.fn(() => Promise.resolve())
    const toggleSidebar = vi.fn()
    const app = mountComposable({
      router: { push },
      store: { currentTaskId: 7 },
      onToggleSidebar: toggleSidebar
    })
    window.dispatchEvent(new KeyboardEvent('keydown', { key: ']', bubbles: true }))
    expect(toggleSidebar).toHaveBeenCalledTimes(1)
    window.dispatchEvent(new KeyboardEvent('keydown', { key: '2', ctrlKey: true, bubbles: true }))
    expect(push).toHaveBeenCalledWith({ name: 'sip', query: { task: 7 } })
    app.unmount()
  })

  it('delegates J/K to a windowed list owner', async () => {
    const app = mountComposable({
      router: { push: vi.fn(() => Promise.resolve()) },
      store: { currentTaskId: 1 }
    })
    host.innerHTML = '<div data-shortcut-list data-shortcut-windowed><div data-shortcut-row tabindex="0">row</div></div>'
    const listener = vi.fn()
    window.addEventListener('workspace-shortcut-step', listener)
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'j', bubbles: true }))
    expect(listener).toHaveBeenCalledTimes(1)
    expect(listener.mock.calls[0][0].detail).toMatchObject({ delta: 1, windowed: true })
    window.removeEventListener('workspace-shortcut-step', listener)
    app.unmount()
  })

  it('dispatches Enter from a focused row so the view can jump to the packet', async () => {
    const app = mountComposable({
      router: { push: vi.fn(() => Promise.resolve()) },
      store: { currentTaskId: 1 }
    })
    const row = document.createElement('div')
    row.setAttribute('data-shortcut-row', '')
    row.tabIndex = -1
    host.appendChild(row)
    row.focus()
    const listener = vi.fn()
    window.addEventListener('workspace-shortcut-enter', listener)
    row.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    expect(listener).toHaveBeenCalledTimes(1)
    window.removeEventListener('workspace-shortcut-enter', listener)
    app.unmount()
  })
})