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
import { computed, ref, watch } from 'vue'
import { api } from '../api'

const props = defineProps({
  caseId: { type: String, required: true },
  clauses: { type: Array, default: () => [] },
})
const open = defineModel({ type: Boolean, default: false })

const loading = ref(false)
const error = ref('')
const findings = ref([])
/** 逐条判定：{name, hint, ok, items}。界面上是一列框，不是一个问题列表 */
const checks = ref([])
/** 打开时方案桌是空的 —— 不做请求，直接说「先选方案」 */
const empty = ref(false)
const checked = ref(false)
const failed = computed(() => checks.value.filter((c) => !c.ok).length)

/** 四类问题四种颜色 —— 维度是「谁在拒绝」，见 ai/app/plan_check.py */
const kindCls = (k) =>
  k === '会被打回' ? 'kind-reject'
    : k === '写了也没用' ? 'kind-useless'
      : k === '法律表述瑕疵' ? 'kind-flaw' : 'kind-confirm'

watch(open, (v) => { if (v) run() })

async function run() {
  // ⚠️ 2026-11-24：没选方案时原来直接发请求，后端 @Size(min=1) 返回 400，
  // 界面上就是一句报错。这里先拦一道，说人话。
  if (!props.clauses.length) {
    error.value = ''
    checked.value = false
    empty.value = true
    return
  }
  empty.value = false
  loading.value = true
  error.value = ''
  findings.value = []
  checked.value = false
  try {
    const res = await api.planCheck(
      props.caseId,
      props.clauses.map((c) => ({ clause_id: String(c.clause_id), text: c.text || '' })))
    findings.value = res.findings || []
    checks.value = res.checklist || []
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
    <div v-if="empty && !loading" class="hint" style="padding: 18px 0">
      请先选好方案再体检 —— 现在方案桌是空的。
    </div>
    <div v-if="loading" class="hint">正在扫…</div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <template v-if="checked && !error">
      <div class="lead">
        <span>八条标准，逐条过一遍</span>
        <span class="lead-count" :class="{ bad: failed }">{{ failed }} 条不合格</span>
      </div>

      <div v-for="(c, i) in checks" :key="i" class="row" :class="{ bad: !c.ok }">
        <span class="bar" />
        <div class="body">
          <div class="name-line">
            <span class="idx">{{ String(i + 1).padStart(2, '0') }}</span>
            <span class="name">{{ c.name }}</span>
            <span class="status" :class="c.ok ? 'st-ok' : 'st-bad'">
              {{ c.ok ? '合格' : '不合格' }}
            </span>
          </div>
          <div class="hint">{{ c.hint }}</div>
          <div v-for="(it, j) in c.items" :key="j" class="why">
            <span class="cid">第 {{ it.clause_id }} 条</span>{{ it.message }}
          </div>
        </div>
      </div>

      <div class="hint" style="margin-top: 12px">
        这些是规则判的，<b>不是判决</b> —— 你觉得没问题就可以照用。
      </div>
    </template>

    <template #footer>
      <el-button @click="open = false">关闭</el-button>
      <el-button v-if="checked" @click="run">重新扫</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
/* 报告式卡片：左侧 4px 色条表示合格 / 不合格，标题右侧放状态，
   正文不再被标签挤成三行。 */
.row {
  position: relative;
  display: flex; gap: 10px; align-items: flex-start;
  border: 1px solid var(--border); border-radius: var(--radius);
  padding: 10px 12px 10px 18px; margin-bottom: 8px;
  background: var(--panel);
}
.row .bar {
  position: absolute; left: 8px; top: 10px; bottom: 10px;
  width: 4px; border-radius: 2px; background: var(--ok);
}
.row.bad .bar { background: var(--bad); }
.body { flex: 1; min-width: 0; }
.name-line { display: flex; align-items: center; gap: 8px; }
.idx {
  font-size: 11px; color: var(--text-3);
  font-variant-numeric: tabular-nums; letter-spacing: 0.5px;
}
.name { font-size: 13px; font-weight: 600; }
.status {
  margin-left: auto; flex: 0 0 auto;
  font-size: 10.5px; font-weight: 600; line-height: 18px;
  padding: 0 8px; border-radius: 999px;
}
.st-ok { background: var(--ok-soft); color: var(--ok-fg); }
.st-bad { background: var(--bad-soft); color: var(--bad-fg); }
.hint { font-size: 12px; color: var(--text-2); margin-top: 2px; }
.why {
  font-size: 12.5px; line-height: 1.75; margin-top: 6px;
  padding-top: 6px; border-top: 1px dashed var(--border);
  color: var(--text-2);
}
.cid { font-size: 11px; color: var(--text-3); margin-right: 6px; }

.lead {
  display: flex; align-items: baseline; justify-content: space-between;
  font-size: 13px; color: var(--text-2); margin-bottom: 12px;
}
.lead-count {
  font-family: var(--font-serif); font-size: 19px; font-weight: 600;
  color: var(--ok-fg);
}
.lead-count.bad { color: var(--bad-fg); }

.ok { padding: 8px 0 4px; }
.ok-hd { font-weight: 600; color: var(--ok); margin-bottom: 8px; }
.item {
  display: flex; gap: 8px; align-items: baseline;
  border: 1px solid var(--border);
  background: var(--surface);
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
.kind-reject { background: var(--bad-soft); color: var(--bad-fg); border: 1px solid var(--bad-line); }
.kind-useless { background: var(--warn-soft); color: var(--warn-fg); border: 1px solid var(--warn-line); }
.kind-confirm { background: var(--accent-soft); color: var(--accent-fg); border: 1px solid var(--accent-line); }
/* 第四类：条款本意没问题、当事人也愿意，但司法确认环节会被驳 */
.kind-flaw { background: #eef1f5; color: #45505e; border: 1px solid #c6ced8; }
</style>
