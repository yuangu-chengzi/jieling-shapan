<script setup>
/**
 * 方案体检：哪些条款摆上桌会被打回。
 *
 * ⚠️ **不调模型**，纯规则，几十毫秒。调解员手上本来就有方案，
 * 不该非得跑完一整场预演（两分钟）才看得到问题。
 *
 * ⚠️ 文案必须诚实：**没扫出问题 ≠ 方案没问题**。
 * 这里只有五条规则 + 底线冲突，不是全科审阅。
 */
import { ref, watch } from 'vue'
import { api } from '../api'

const props = defineProps({
  caseId: { type: String, required: true },
  clauses: { type: Array, default: () => [] },
})
const open = defineModel({ type: Boolean, default: false })

const loading = ref(false)
const error = ref('')
const findings = ref([])
const checked = ref(false)

watch(open, (v) => { if (v) run() })

async function run() {
  loading.value = true
  error.value = ''
  findings.value = []
  checked.value = false
  try {
    const res = await api.planCheck(
      props.caseId,
      props.clauses.map((c) => ({ clause_id: String(c.clause_id), text: c.text || '' })))
    findings.value = res.findings || []
    checked.value = true
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <el-dialog v-model="open" title="方案体检" width="720px">
    <div v-if="loading" class="hint">正在扫…</div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <template v-if="checked && !error">
      <div v-if="!findings.length" class="ok">
        <div class="ok-hd">这几条规则都没扫出问题</div>
        <div class="hint">
          但<b>没扫出问题 ≠ 方案没问题</b>。这里只查五类：给案外人派活、
          让既有协议失效、要求进对方家里、罚则过重、撞当事人底线。
          公平性、法律风险、能不能执行，还是要你自己看。
        </div>
      </div>

      <template v-else>
        <div class="lead">
          扫出 <b>{{ findings.length }}</b> 处摆上桌大概率会被打回的地方：
        </div>
        <div v-for="(f, i) in findings" :key="i" class="item">{{ f }}</div>
        <div class="hint" style="margin-top: 12px">
          这些是规则判的，<b>不是判决</b> —— 你觉得没问题就可以照用。
        </div>
      </template>
    </template>

    <template #footer>
      <el-button @click="open = false">关闭</el-button>
      <el-button v-if="checked" @click="run">重新扫</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.ok { padding: 8px 0 4px; }
.ok-hd { font-weight: 600; color: var(--ok); margin-bottom: 8px; }
.lead { font-size: 13px; color: var(--text-2); margin-bottom: 10px; }
.item {
  border: 1px solid var(--bad);
  background: var(--bad-soft);
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 8px;
  font-size: 13px;
  line-height: 1.75;
  color: var(--text);
}
</style>
