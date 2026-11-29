import { expect, it, vi } from 'vitest'
import { resolveTaskContext } from '../src/router/taskNavigation'

const store = (currentTaskId = null) => ({ currentTaskId, setCurrent: vi.fn() })
it('首页独立于上次打开的任务', () => {
  const tasks = store(17)
  expect(resolveTaskContext({name:'workbench'}, tasks)).toBeUndefined()
  expect(tasks.setCurrent).not.toHaveBeenCalled()
})
it.each(['sip', 'media', 'diagnostics', 'packets', 'insight'])('%s 有显式任务时采用该任务', name => {
  const tasks = store(12)
  const route = {name, path:'/'+name, query:{task:'17', number:'24'}, hash:'#detail'}
  expect(resolveTaskContext(route, tasks)).toBeUndefined()
  expect(tasks.setCurrent).toHaveBeenCalledWith(17)
})
it.each(['sip', 'media', 'diagnostics', 'packets', 'insight'])('%s 无任务参数时跳任务列表空态，不再静默套用上次任务', name => {
  const route = {name, path:'/'+name, query:{number:'24'}, hash:'#detail'}
  expect(resolveTaskContext(route, store(17))).toEqual({
    name:'tasks', query:{task_missing:'1'}
  })
})
it('显式任务覆盖之前打开的抓包', () => {
  const tasks = store(12)
  resolveTaskContext({name:'packets', query:{task:'17'}}, tasks)
  expect(tasks.setCurrent).toHaveBeenCalledWith(17)
})
it('缺少任务参数回到任务列表并带 task_missing', () => {
  expect(resolveTaskContext({name:'sip', query:{}}, store())).toEqual({
    name:'tasks', query:{task_missing:'1'}
  })
})
it('无效的任务参数回到任务列表并带原始 id', () => {
  for (const task of ['abc', '-2', '0']) {
    expect(resolveTaskContext({name:'sip', query:{task}}, store())).toEqual({
      name:'tasks', query:{task_error: task}
    })
  }
})
it('会话详情无任务参数时清掉旧任务，由页面自行从会话反推', () => {
  const tasks = store(17)
  expect(resolveTaskContext({name:'session-detail', params:{id:'5'}, query:{}}, tasks)).toBeUndefined()
  expect(tasks.setCurrent).toHaveBeenCalledWith(null)
})
it('会话详情带非法任务参数时回到任务列表并带原始 id', () => {
  expect(resolveTaskContext({name:'session-detail', params:{id:'5'}, query:{task:'abc'}}, store())).toEqual({
    name:'tasks', query:{task_error:'abc'}
  })
})
