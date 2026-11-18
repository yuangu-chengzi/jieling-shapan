<script setup>
/**
 * 方案体检：哪些条款摆上桌会被打回。
 *
 * ⚠️ **不调模型**，纯规则，几十毫秒。调解员手上本来就有方案，
 * 不该非得跑完一整场预演（两分钟）才看得到问题。
 *
 * ⚠️ 文案必须诚实：**没扫出问题 ≠ 方案没问题**。
 * 这里是七条规则 + 底线冲突，不是全科审阅。
 *
 * ⚠️ 2026-11-18 修过一次文案漂移：界面上写的还是「五类」，规则其实已经有八项 ——
 * 「缺司法确认就写强制执行」「日利率过高」「占用消防通道/保留违建」三条加了没同步。
 * **改规则时顺手看一眼这里**，界面在替我们下结论。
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

/** 四类问题四种颜色 —— 维度是「谁在拒绝」，见 ai/app/plan_check.py */
const kindCls = (k) =>
  k === '会被打回' ? 'kind-reject'
    : k === '写了也没用' ? 'kind-useless'
      : k === '法律表述瑕疵' ? 'kind-flaw' : 'kind-confirm'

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
          但<b>没扫出问题 ≠ 方案没问题</b>。这里查的是八条固定规则：
          给案外人派活、让既有协议失效、要求进对方家里、罚则过重、
          违约金日利率过高、没走司法确认就写强制执行、
          约定占用消防通道或保留违建、撞当事人底线。
          <br>
          <b>规则认的是条款里写得明不明白。</b>只写「天井搭建物」不写「未取得规划许可」，
          它判不出是不是违建 —— 这类要你自己核。
          公平性、能不能执行，也还是你自己看。
        </div>
      </div>

      <template v-else>
        <div class="lead">
          扫出 <b>{{ findings.length }}</b> 处需要注意的地方，分四类：
        </div>
        <div v-for="(f, i) in findings" :key="i" class="item">
          <span class="kind" :class="kindCls(f.kind)">{{ f.kind }}</span>
          <span>{{ f.message }}</span>
        </div>
        <div class="hint" style="margin-top: 12px">
          <b>会被打回</b>：当事人不接受这个内容 ·
          <b>写了也没用</b>：约束不到案外人 ·
          <b>要先确认</b>：推演出来的折中，上桌前单独问 ·
          <b>法律表述瑕疵</b>：双方都愿意，但法院在司法确认时会驳
          <br>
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
  display: flex; gap: 8px; align-items: baseline;
  border: 1px solid var(--border);
  background: #fafbfc;
  border-radius: 8px;
  padding: 10px 12px;
  margin-bottom: 8px;
  font-size: 13px;
  line-height: 1.75;
  color: var(--text);
}
.kind {
  flex: 0 0 auto; font-size: 11px; font-weight: 600;
  padding: 0 7px; border-radius: 4px; white-space: nowrap;
}
.kind-reject { background: var(--bad-soft); color: var(--bad); border: 1px solid var(--bad); }
.kind-useless { background: var(--warn-soft); color: var(--warn); border: 1px solid var(--warn); }
.kind-confirm { background: var(--accent-soft); color: var(--accent); border: 1px solid var(--accent); }
/* 第四类：条款本意没问题、当事人也愿意，但司法确认环节会被驳 */
.kind-flaw { background: #eef1f5; color: #45505e; border: 1px solid #c6ced8; }
</style>
