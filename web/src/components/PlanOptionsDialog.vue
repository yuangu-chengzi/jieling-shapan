<script setup>
/**
 * AI 起草的几份候选初始方案，单选一份填进方案桌。
 *
 * ⚠️ 这里出来的东西**不落库** —— 是草稿，不是版本。
 *    调解员选中之后还要走「存为版本」。
 */
import { ref, watch } from 'vue'
import { api } from '../api'

const props = defineProps({
  caseId: { type: String, required: true },
})
const emit = defineEmits(['pick'])
const open = defineModel({ type: Boolean, default: false })

const loading = ref(false)
const error = ref('')
const options = ref([])
const warnings = ref([])
const picked = ref('')
const elapsed = ref(0)
let timer = null

// 打开就自动起草 —— 让用户再点一次「生成」是多此一举。
// 但这一下要调模型、约 30 秒，所以必须显示秒数，否则像卡死了。
watch(open, (v) => {
  if (v) generate()
  else stopTimer()
})

function startTimer() {
  elapsed.value = 0
  stopTimer()
  timer = setInterval(() => { elapsed.value += 1 }, 1000)
}
function stopTimer() {
  if (timer) clearInterval(timer)
  timer = null
}

async function generate() {
  loading.value = true
  error.value = ''
  options.value = []
  warnings.value = []
  picked.value = ''
  startTimer()
  try {
    const res = await api.planOptions(props.caseId, 3)
    options.value = res.options || []
    warnings.value = res.warnings || []
    if (options.value.length) picked.value = options.value[0].key
    if (!options.value.length) error.value = '这次没起草出方案，再试一次'
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
    stopTimer()
  }
}

function use() {
  const o = options.value.find((x) => x.key === picked.value)
  if (!o) return
  emit('pick', o)
  open.value = false
}
</script>

<template>
  <el-dialog v-model="open" title="AI 起草初始方案" width="820px" :close-on-click-modal="false">
    <div v-if="loading" class="waiting">
      <div class="spin" />
      <div class="wait-hd">正在起草 3 份方案…</div>
      <div class="hint">
        已等 {{ elapsed }} 秒。这一步要调模型，通常 30 秒左右。
      </div>
      <div class="hint">三份的倾向不同，不是同一份换措辞 —— 所以要多花点时间。</div>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <template v-if="!loading && options.length">
      <div class="lead hint">
        选中一份 → 填进方案桌。<b>填进去还只是草稿</b>，要再点「存为版本」才算数。
      </div>

      <el-radio-group v-model="picked" class="opts">
        <!-- ⚠️ 用 div 不用 label：el-radio 自己渲染一个 label，
             套在外面会变成 label 嵌 label，点一下跳两下 -->
        <div
          v-for="o in options" :key="o.key"
          class="opt" :class="{ on: picked === o.key }"
          @click="picked = o.key"
        >
          <el-radio :value="o.key" class="opt-radio">
            <span class="opt-label">{{ o.label }}</span>
          </el-radio>
          <div class="opt-why">{{ o.why }}</div>
          <ol class="opt-clauses">
            <li v-for="c in o.clauses" :key="c.clause_id">{{ c.text }}</li>
          </ol>
        </div>
      </el-radio-group>

      <el-alert v-for="(w, i) in warnings" :key="i" :title="w" type="warning"
                :closable="false" show-icon style="margin-top: 8px" />
    </template>

    <template #footer>
      <el-button v-if="!loading" @click="open = false">取消</el-button>
      <el-button v-if="!loading" @click="generate">重新起草</el-button>
      <el-button v-if="!loading" type="primary" :disabled="!picked" @click="use">
        用「{{ options.find((o) => o.key === picked)?.label || '这一份' }}」填入方案桌
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.waiting { padding: 26px 10px 34px; text-align: center; }
.spin {
  width: 30px; height: 30px; margin: 0 auto 14px;
  border: 3px solid var(--border); border-top-color: var(--accent);
  border-radius: 50%; animation: spin 0.9s linear infinite;
}
@keyframes spin { to { transform: rotate(360deg); } }
.wait-hd { font-weight: 600; margin-bottom: 8px; }

.lead { margin-bottom: 12px; }

.opts { display: flex; flex-direction: column; gap: 10px; width: 100%; }
.opt {
  display: block; width: 100%;
  border: 1px solid var(--border); border-radius: 10px;
  padding: 12px 14px; cursor: pointer; transition: border-color .15s, background .15s;
  background: #fafbfc;
}
.opt:hover { border-color: var(--accent); }
.opt.on { border-color: var(--accent); background: var(--accent-soft); }
.opt-radio { height: auto; }
.opt-label { font-weight: 600; font-size: 14px; }
.opt-why {
  margin: 6px 0 8px 24px;
  font-size: 13px; color: var(--text-2); line-height: 1.7;
}
.opt-clauses {
  margin: 0 0 0 24px; padding-left: 18px;
  font-size: 13px; line-height: 1.85; color: var(--text);
}
</style>
