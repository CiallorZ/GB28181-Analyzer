<script setup>
/**
 * 统一页面导航条
 *
 * 全站统一：返回按钮 + 面包屑 + 右侧操作区。
 * 返回逻辑优先用浏览器历史，无历史时回落到首页。
 */
import BackButton from './BackButton.vue'
import { computed } from 'vue'
import { useRouter } from 'vue-router'

const props = defineProps({
  title: { type: String, default: '' },
  sub: { type: String, default: '' },
  // [{ label, to }]  最后一项为当前页
  crumbs: { type: Array, default: () => [] },
  backTo: { type: String, default: '' }
})

const router = useRouter()

const items = computed(() => {
  if (props.crumbs.length) {
    const taskId = router.currentRoute.value.query.task
    // 只要链接带 ?task 就注入“任务 #id”，不限面包屑段数；非法 id 由路由
    // 守卫先行拦截，这里再防一次，避免渲染出“任务 #abc”。
    if (taskId && /^\d+$/.test(String(taskId)) && props.crumbs.length >= 2
        && !props.crumbs.some(crumb => crumb.to === '/tasks/' + taskId)) {
      return [props.crumbs[0], { label: '任务 #' + taskId, to: '/tasks/' + taskId }, ...props.crumbs.slice(1)]
    }
    return props.crumbs
  }
  return [{ label: '工作台', to: '/' }, { label: props.title }]
})
</script>

<template>
  <div class="pnav">

    <div class="heading">
    <nav class="crumbs" aria-label="面包屑">
      <BackButton :fallback="backTo || items.at(-2)?.to || '/'" />
      <template v-for="(c, i) in items" :key="i">
        <router-link v-if="c.to && i < items.length - 1" :to="c.to" class="crumb">
          {{ c.label }}
        </router-link>
        <span v-else class="crumb cur" aria-current="page">{{ c.label }}</span>
        <span v-if="i < items.length - 1" class="sep">/</span>
      </template>
    </nav>

    <div class="pnav-title" v-if="title">
      <h1 class="t">{{ title }}</h1>
      <div v-if="sub" class="s">{{ sub }}</div>
    </div>
    </div>


    <div class="acts">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.pnav {
  display: flex; align-items: center; gap: var(--space-4);
  padding: var(--space-2) 0 var(--space-5);
  margin-bottom: var(--space-4);
  border-bottom: 1px solid var(--line);
  flex-wrap: wrap;
}
.crumbs {
  display: flex; align-items: center; flex-wrap: wrap; gap: 6px;
  font-size: var(--fs-sm);
}
.crumb {
  color: var(--text-3);
  transition: color var(--dur-xs);
}
a.crumb:hover { color: var(--text); text-decoration: none; }
.crumb.cur { color: var(--text); font-weight: 500; }
.sep { color: var(--text-4); font-size: 10px; }

.heading { min-width: 0; flex: 1 1 250px; }
.pnav-title { margin-top: var(--space-2); }
.pnav-title .t {
  font-family: var(--font-heading);
  font-size: var(--fs-display); font-weight: 700;
  letter-spacing: -.025em; line-height: 1.2;
}
.pnav-title .s {
  font-size: var(--fs-sm); color: var(--text-3);
  margin-top: 5px;
}
.acts:empty { display: none; }
.acts { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
@media (max-width: 720px) { .acts { flex-basis: 100%; } .pnav { align-items: flex-start; } }
.crumbs :deep(.back-button) { width: 28px; height: 28px; min-height: 28px; background: transparent; border: 0; color: var(--text-3); }
</style>
