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

/**
 * 三个位置先摆好，写一份填一份。
 *
 * ⚠️ **必须先占位再填**，不能「来一份追加一份」—— 否则第二份先写完的时候，
 * 用户以为它是第一份，等他点的时候位置又变了。
 */
const slots = ref([])
/** 每份条款展不展开。默认收起 —— 先看倾向和理由，想看细节再点 › */
const expanded = ref([false, false, false])
/** 模型「想」了多少字。实测起草方案前 17 秒都在思考，不显示这个就是干等。 */
const thinkChars = ref(0)
const resetSlots = () => {
  slots.value = Array.from({ length: 3 }, () => ({ option: null, writing: false }))
  expanded.value = [false, false, false]
  thinkChars.value = 0
}
resetSlots()

// 打开就自动起草 —— 让用户再点一次「生成」是多此一举。
watch(open, (v) => { if (v) generate() })

async function generate() {
  loading.value = true
  error.value = ''
  options.value = []
  warnings.value = []
  picked.value = ''
  resetSlots()
  try {
    const res = await api.planOptionsStream(props.caseId, 3, (ev) => {
      if (ev.type === 'thinking') {
        thinkChars.value = ev.chars || 0
        return
      }
      const i = ev.index
      if (i == null || !slots.value[i]) return
      if (ev.type === 'writing') {
        slots.value[i] = { ...slots.value[i], writing: true }
      } else if (ev.type === 'option') {
        slots.value[i] = { option: ev.option, writing: false }
        // 第一份一到就默认选中，后面的可以慢慢写
        if (!picked.value) picked.value = ev.option.key
      }
    })
    options.value = res.options || []
    warnings.value = res.warnings || []
    // 最终结果为准：流里那份和这里的是同一个对象，但顺序、过滤以 done 为准
    slots.value = options.value.map((o) => ({ option: o, writing: false }))
    // ⚠️ 2026-11-24：这里原来无条件 `picked = 第一份`。
    // 实测：用户看到折中先出来、选了折中，等偏向乙方也写完（done 事件）时，
    // **选择会自己跳回偏向甲方**。只在还没选的时候才默认选第一份。
    if (options.value.length && !picked.value) picked.value = options.value[0].key
    if (!options.value.length) error.value = '这次没起草出方案，再试一次'
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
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
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <div class="lead hint">
      <template v-if="slots.some((s) => s.option)">
        选中一份 → 填进方案桌，可以接着改。<b>点「开始沙盘推演」时会自动存成一版</b>。
      </template>
      <!-- ⚠️ 必须把「模型在想」和「模型在写」分开说。
           只显示「正在起草」的话，前 17 秒看起来和卡死没区别 —— 而那是
           实测出来的真实等待（思维链走的是另一路，不是正文）。 -->
      <template v-else-if="thinkChars">
        模型正在思考…（已 {{ thinkChars }} 字）
      </template>
      <template v-else>正在起草 3 份方案…</template>
    </div>

    <el-radio-group v-model="picked" class="opts">
      <!-- ⚠️ 三个位置先摆好，写一份填一份。不能「来一份追加一份」——
           否则第二份先写完时用户以为它是第一份，等他点的时候位置又变了 -->
      <template v-for="(s, i) in slots" :key="i">
        <!-- ⚠️ 用 div 不用 label：el-radio 自己渲染一个 label，
             套在外面会变成 label 嵌 label，点一下跳两下 -->
        <div
          v-if="s.option" :key="'o' + i"
          class="opt" :class="{ on: picked === s.option.key }"
          @click="picked = s.option.key"
        >
          <!-- 默认只露一行：标签 + 条数 + 一句话理由。
               三份条款全展开的话，第一眼要读十几条，光看就要一分钟
               （2026-11-22 用户：「第一眼全看一遍有点费时间」）。 -->
          <div class="opt-hd">
            <el-radio :value="s.option.key" class="opt-radio">
              <span class="opt-label">{{ s.option.label }}</span>
              <span class="opt-n">{{ s.option.clauses.length }} 条</span>
            </el-radio>
            <button class="opt-toggle" :class="{ open: expanded[i] }"
                    :title="expanded[i] ? '收起条款' : '展开条款'"
                    @click.stop="expanded[i] = !expanded[i]">›</button>
          </div>
          <div class="opt-why">{{ s.option.why }}</div>
          <ol v-if="expanded[i]" class="opt-clauses">
            <li v-for="c in s.option.clauses" :key="c.clause_id">{{ c.text }}</li>
          </ol>
        </div>

        <div v-else :key="'p' + i" class="opt opt-pending">
          <span v-if="s.writing" class="spin sm" />
          <span v-else class="dot" />
          <span class="hint">
            {{ s.writing ? `正在写第 ${i + 1} 份…` : `第 ${i + 1} 份排队中` }}
          </span>
        </div>
      </template>
    </el-radio-group>

    <el-alert v-for="(w, i) in warnings" :key="i" :title="w" type="warning"
              :closable="false" show-icon style="margin-top: 8px" />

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
.spin {
  display: inline-block; width: 30px; height: 30px; margin: 0 auto 14px;
  border: 3px solid var(--border); border-top-color: var(--accent);
  border-radius: 50%; animation: spin 0.9s linear infinite;
}
.spin.sm { width: 13px; height: 13px; border-width: 2px; margin: 0 6px 0 0;
           vertical-align: -2px; }
@keyframes spin { to { transform: rotate(360deg); } }

/* 还没写出来的位置：虚线框，一眼看出「这里还会有一份」 */
.opt-pending {
  display: flex; align-items: center; gap: 4px;
  border-style: dashed; background: transparent;
  padding: 14px; cursor: default;
}
.opt-pending .dot {
  display: inline-block; width: 8px; height: 8px; border-radius: 50%;
  background: var(--border); margin-right: 6px;
}
.waiting-foot { margin-top: 10px; text-align: center; }

.lead { margin-bottom: 12px; }

.opts { display: flex; flex-direction: column; gap: 10px; width: 100%; }
.opt {
  display: block; width: 100%;
  border: 1px solid var(--border); border-radius: 10px;
  padding: 12px 14px; cursor: pointer; transition: border-color .15s, background .15s;
  background: var(--surface);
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
.opt-hd { display: flex; align-items: center; gap: 6px; }
.opt-n { margin-left: 8px; font-size: 12px; color: var(--text-2); font-weight: 400; }
.opt-toggle {
  margin-left: auto; flex: 0 0 auto;
  width: 24px; height: 24px; line-height: 1;
  border: 1px solid var(--border); border-radius: 6px;
  background: var(--panel); color: var(--text-2);
  font-size: 17px; cursor: pointer;
  transition: transform .15s, background .15s;
}
.opt-toggle:hover { background: var(--accent-soft); }
.opt-toggle.open { transform: rotate(90deg); }
</style>
