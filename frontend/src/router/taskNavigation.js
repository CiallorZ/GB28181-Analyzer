// Detailed views retain the capture identity in copied links and browser history.
//
// A deep link must never silently fall back to the last-opened task from
// localStorage: showing the wrong task's evidence is worse than showing none.
//   - No ?task on a task-scoped detail view -> task list with ?task_missing=1
//     (TasksView renders the "please pick a task" empty state).
//   - An invalid ?task -> task list with ?task_error=<raw id> so the list can
//     explain that the link is wrong or the task no longer exists.
//   - /sessions/:id carries no task in its in-app links: clear any stale
//     current task instead of redirecting; SessionDetailView re-derives the
//     task from the session itself once it loads.
const TASK_VIEWS = ['sip', 'media', 'diagnostics', 'insight', 'packets']

function parseTaskId(raw) {
  if (raw == null || raw === '') return null
  const id = Number(raw)
  return Number.isSafeInteger(id) && id > 0 ? id : null
}

export function resolveTaskContext(to, store) {
  if (to.name === 'task') store.setCurrent(Number(to.params.id))

  if (to.name === 'session-detail') {
    if (to.query.task == null || to.query.task === '') {
      // No task context on this link: drop the stale one rather than letting
      // the sidebar and top bar keep pointing at the previous task.
      if (store.currentTaskId != null) store.setCurrent(null)
      return undefined
    }
    const id = parseTaskId(to.query.task)
    if (id == null) return { name: 'tasks', query: { task_error: String(to.query.task) } }
    store.setCurrent(id)
    return undefined
  }

  if (TASK_VIEWS.includes(to.name)) {
    if (to.query.task == null || to.query.task === '') {
      return { name: 'tasks', query: { task_missing: '1' } }
    }
    const id = parseTaskId(to.query.task)
    if (id == null) return { name: 'tasks', query: { task_error: String(to.query.task) } }
    store.setCurrent(id)
  }
}
