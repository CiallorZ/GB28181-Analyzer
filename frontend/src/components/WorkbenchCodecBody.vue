<!--
  工作台结果瀑布 · 编码区正文（R4-F-01 首屏预算补偿）

  D-07 补偿方向：WorkbenchView 结果瀑布区拆为异步子组件。编码区正文
  （KPI 卡片 + 编码表 + 解析说明）只在已完成任务且有编码数据时渲染，
  走 asyncView（加载中 / 失败态 / 10 秒超时与其它瀑布区一致）。

  刻意只拆正文、不拆外壳：<section id="sec-codec"> 仍留在
  WorkbenchView.vue 里，滚动监听（setupScrollSpy 按 id 找元素）、
  章节跳转（scrollTo）、入场 stagger（section.rise:nth-of-type）
  都依赖外壳同步存在；外壳的折叠头（sec-head）也不动。
  子组件只收两个纯数据 prop，不碰 store / router / 图表。
-->
<script setup>
defineProps({
  codecList: { type: Array, required: true },
  codecSummary: { type: Object, required: true }
})
</script>

<template>
  <template v-if="codecList.length">
    <div class="codec-kpis">
      <div class="ck">
        <i>编码格式</i>
        <b>{{ codecSummary.codecs.join(' / ') || '未识别' }}</b>
      </div>
      <div class="ck">
        <i>分辨率</i>
        <b>{{ codecSummary.resolution || '未解析' }}</b>
      </div>
      <div class="ck">
        <i>总帧数</i>
        <b>{{ codecSummary.totalFrames ?? '—' }}</b>
      </div>
      <div class="ck">
        <i>关键帧</i>
        <b>{{ codecSummary.totalKeyframes ?? '—' }}</b>
      </div>
    </div>

    <div class="codec-table mt-20">
      <table class="tbl">
        <thead>
          <tr>
            <th>SSRC</th><th>编码</th><th>Profile / Level</th>
            <th>分辨率</th><th>帧数</th><th>关键帧</th>
            <th>参数集</th><th>PS 包</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="x in codecList" :key="x.id">
            <td class="mono">0x{{ x.ssrc?.toString(16) }}</td>
            <td>
              <span v-if="x.codec" class="badge brand">{{ x.codec }}</span>
              <span v-else class="text-na">未识别</span>
            </td>
            <td class="mono-sm">
              {{ x.ps?.video?.profile || '—' }}
              <template v-if="x.ps?.video?.level"> / L{{ x.ps.video.level }}</template>
              <template v-if="x.ps?.video?.bit_depth"> · {{ x.ps.video.bit_depth }} bit</template>
            </td>
            <td class="mono-sm">
              {{ x.width && x.height ? `${x.width}×${x.height}` : '—' }}
            </td>
            <td class="num">{{ x.frameCount ?? '—' }}</td>
            <td class="num" :class="x.keyframeCount ? 'text-ok' : ''">
              {{ x.keyframeCount ?? '—' }}
            </td>
            <td>
              <span v-if="x.ps?.video?.has_sps && x.ps?.video?.has_pps"
                    class="badge ok">SPS+PPS</span>
              <span v-else-if="x.ps?.video?.has_sps" class="badge warning">仅 SPS</span>
              <span v-else class="badge critical">缺失</span>
            </td>
            <td class="num">{{ x.ps?.pack_count ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="info-box mt-14">
      <strong>解析说明</strong>：分辨率与帧结构由 SPS 解析得出，不依赖 ffmpeg。
      若抓包起始于 GOP 中间，可能缺少参数集导致无法解析——
      此时显示「未识别」而非猜测值。
      <template v-if="codecList.some(x => x.psSampled)">
        编码结构只取样流开头 60 秒或 256 MiB，媒体质量指标仍覆盖完整流。
      </template>
    </div>
  </template>
  <div v-else class="empty">
    没有可解析的视频 ES 数据
    <div class="hint">
      可能原因：未捕获媒体流、载荷非 PS 封装、或抓包不完整
    </div>
  </div>
</template>

<style scoped>
/* 编码（自 WorkbenchView.vue 的 <style scoped> 原样移入，类名不变） */
.codec-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
}
.ck {
  background: var(--surface-2);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 13px 16px;
}
.ck i {
  display: block; font-size: 10.5px;
  color: var(--text-4); font-style: normal; margin-bottom: 5px;
}
.ck b {
  font-size: 16px; font-weight: 650;
  color: var(--text); letter-spacing: -.3px;
}
.codec-table {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  overflow: hidden;
}
</style>
