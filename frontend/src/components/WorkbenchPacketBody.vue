<!--
  工作台结果瀑布 · 报文区正文（R4-F-01 首屏预算补偿，第三块）

  与 WorkbenchCodecBody / WorkbenchDiagBody 同一模式：只拆正文、不拆外壳。
  <section id="sec-packet"> 与折叠头仍留在 WorkbenchView.vue，
  滚动监听与章节跳转不受影响。行点击 / Enter / Space 经 go-packet
  事件回父组件跳页（跳页前父组件记返回上下文，与原地一致）。
  报文表无本区私有样式（.tbl / .mono / .proto 等均为全局 token），
  故本文件无 <style>。
-->
<script setup>
defineProps({
  packets: { type: Array, required: true }
})
defineEmits(['go-packet'])
</script>

<template>
  <table class="tbl clickable">
    <thead>
      <tr><th>#</th><th>时间</th><th>协议</th><th>源 → 目的</th><th>长度</th></tr>
    </thead>
    <tbody>
      <tr v-for="p in packets" :key="p.id" tabindex="0" @click="$emit('go-packet', p.packet_number)" @keydown.enter="$emit('go-packet', p.packet_number)" @keydown.space.prevent="$emit('go-packet', p.packet_number)">
        <td class="mono">{{ p.packet_number }}</td>
        <td class="mono-sm">{{ p.timestamp?.toFixed(3) }}</td>
        <td><span class="proto">{{ p.protocol }}</span></td>
        <td class="mono-sm truncate" style="max-width:340px">
          {{ p.source_ip }}:{{ p.source_port ?? '-' }} →
          {{ p.destination_ip }}:{{ p.destination_port ?? '-' }}
        </td>
        <td class="num">{{ p.length }}</td>
      </tr>
    </tbody>
  </table>
  <div v-if="!packets.length" class="empty">暂无报文</div>
</template>
