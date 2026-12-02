<script setup>
import { onMounted, ref } from 'vue'
import { api } from './api'
import CaseList from './views/CaseList.vue'
import CaseWorkbench from './views/CaseWorkbench.vue'

const view = ref('list')
const currentCaseId = ref('')
const model = ref('')

function openCase(id) {
  currentCaseId.value = id
  view.value = 'case'
}
function backToList() {
  view.value = 'list'
  currentCaseId.value = ''
}

onMounted(async () => {
  try {
    const h = await api.health()
    model.value = h.llm
  } catch {
    /* 健康检查失败不影响用 */
  }
})
</script>

<template>
  <div class="app">
    <header class="topbar">
      <div class="brand">
        <span class="dot" />解铃沙盘
        <small>调解方案推演</small>
      </div>
      <div class="spacer" />
      <span class="model-tag">{{ model ? `模型：${model}` : '' }}</span>
    </header>

    <!-- 用 v-show 而不是 v-if：切回列表时工作台的状态不丢 -->
    <CaseList v-show="view === 'list'" @open="openCase" />
    <CaseWorkbench
      v-if="currentCaseId"
      v-show="view === 'case'"
      :case-id="currentCaseId"
      @back="backToList"
    />
  </div>
</template>
