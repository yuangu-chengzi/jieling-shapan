<script setup>
/**
 * 分叉实验的入口弹窗（P5）。
 *
 * 同一条对话历史，改一个人的底线，分成两支往下跑 ——
 * 比较的是「同一个过去下的两个未来」，不是两次独立推演。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'

const props = defineProps({
  neg: { type: Object, default: null },
})
const emit = defineEmits(['created'])
const open = defineModel({ type: Boolean, default: false })

const busy = ref(false)
const error = ref('')
const role = ref('')
const forkRound = ref(1)
const targetRounds = ref(6)
const variants = reactive([
  { label: '分支 A', position: '', bottom_line: '' },
  { label: '分支 B', position: '', bottom_line: '' },
])

const personas = computed(() => props.neg?.personas || {})
const roleKeys = computed(() => Object.keys(personas.value))
const partyCount = computed(() =>
  props.neg?.party_count || roleKeys.value.length || 2)
const roundsDone = computed(() =>
  Math.floor((props.neg?.turns || []).length / partyCount.value))
const roundOptions = computed(() =>
  Array.from({ length: Math.max(0, roundsDone.value) }, (_, i) => i + 1))
const maxTurn = computed(() => forkRound.value * partyCount.value)

function fillFrom(roleKey) {
  const p = personas.value[roleKey]
  if (!p) return
  variants[0].position = p.position || ''
  variants[1].position = p.position || ''
  variants[0].bottom_line = p.bottom_line || ''
  variants[1].bottom_line = p.bottom_line || ''
  variants[0].label = `${roleKey}·原样`
  variants[1].label = `${roleKey}·改后`
}

watch(open, (v) => {
  if (!v || !props.neg) return
  error.value = ''
  role.value = roleKeys.value[0] || roleKeys.value[1] || ''
  forkRound.value = Math.max(1, roundsDone.value)
  targetRounds.value = Math.min(12,
    Math.max(props.neg.max_rounds || 6, forkRound.value + 2))
  fillFrom(role.value)
})

watch(role, (v) => { if (open.value && v) fillFrom(v) })

async function submit() {
  error.value = ''
  if (!role.value) return
  const a = variants[0].bottom_line.trim()
  const b = variants[1].bottom_line.trim()
  if (!a || !b) {
    error.value = '两支都得填底线，不然 AI 会自己估一个，两支就分不清了'
    return
  }
  const ap = variants[0].position.trim()
  const bp = variants[1].position.trim()
  if (a === b && ap === bp) {
    error.value = '两支改得一模一样 —— 这样分不出来。至少改一处：立场，或者底线。只改立场也可以'
    return
  }
  if (forkRound.value < 1) {
    error.value = '至少要跑完一轮才能分叉'
    return
  }
  busy.value = true
  try {
    const res = await api.createFork(
      props.neg.neg_id,
      maxTurn.value,
      variants.map((v, i) => ({
        // 标签是给对比表看的，由「改谁 + 原样/改后」自动生成，不让用户改 ——
        // 改了不会影响推演，只会让两支在对比/历史里对不上号
        label: `${role.value}·${i === 0 ? '原样' : '改后'}`,
        role: role.value,
        position: v.position.trim(),
        bottom_line: v.bottom_line.trim(),
      })),
      targetRounds.value,
    )
    emit('created', res)
    open.value = false
    ElMessage.success('两支已经开好，跑起来看看')
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-dialog v-model="open" title="分叉实验" width="720px" append-to-body>
    <div class="fd-hd">
      <span class="fd-tagline">看另一条路怎么走</span>
      同一条对话历史，只改<b>{{ role || '一方' }}</b>的公开立场或底线 ——
      两支的前 <b>{{ maxTurn }}</b> 句完全一样，之后各自往下跑。
    </div>

    <el-alert v-if="!roundOptions.length" type="warning" :closable="false" show-icon
              style="margin-top: 12px"
              title="至少跑完一轮才能分叉 —— 先让双方各说一句" />

    <el-form v-else label-width="92px" style="margin-top: 14px">
      <el-form-item label="从哪分叉">
        <el-select v-model="forkRound" style="width: 260px">
          <el-option v-for="r in roundOptions" :key="r"
                     :value="r" :label="`第 ${r} 轮结束（前 ${r * partyCount} 句）`" />
        </el-select>
        <span class="hint" style="margin-left: 10px">
          这一轮之前的对话，两支完全相同
        </span>
      </el-form-item>

      <el-form-item label="改谁的立场">
        <el-radio-group v-model="role">
          <el-radio-button v-for="r in roleKeys" :key="r" :value="r">
            {{ personas[r]?.name || r }}（{{ r }}）
          </el-radio-button>
        </el-radio-group>
      </el-form-item>

      <div class="fd-vsection">
        <div v-for="(v, i) in variants" :key="i" class="fd-variant">
          <div class="fd-vhd">
            <span class="fd-vname">分支 {{ i === 0 ? 'A' : 'B' }}</span>
            <span class="fd-tag">{{ v.label }}</span>
          </div>
          <div class="fd-fields">
            <label class="fd-field">
              <span class="fd-field-name">公开立场</span>
              <el-input v-model="v.position" type="textarea" :rows="2" resize="none"
                        placeholder="对方能听到的：硬气 / 软化 / 换说法" />
            </label>
            <label class="fd-field">
              <span class="fd-field-name">私密底线</span>
              <el-input v-model="v.bottom_line" type="textarea" :rows="2" resize="none"
                        placeholder="写具体数字，模型才知道停在哪儿" />
            </label>
          </div>
        </div>
      </div>

      <el-form-item label="目标轮数">
        <el-input-number v-model="targetRounds" :min="forkRound + 1" :max="12" size="small" />
        <span class="hint" style="margin-left: 10px">跑到第几轮出推荐方案</span>
      </el-form-item>
    </el-form>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <template #footer>
      <el-button @click="open = false">取消</el-button>
      <el-button type="primary" :loading="busy" :disabled="!roundOptions.length"
                 @click="submit">开两条分支</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.fd-hd {
  font-size: 13px; line-height: 1.7; color: var(--text-2);
  background: var(--accent-soft); border-radius: 8px; padding: 10px 12px;
}
/* 和 el-form 的 label-width 对齐；分支头一行放「分支 A + 甲方·原样」 */
.fd-vsection { padding-left: 92px; margin-bottom: 16px; }
.fd-variant { margin-bottom: 10px; }
.fd-vhd { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.fd-vname { font-size: 13px; font-weight: 600; color: var(--text); }
.fd-tag {
  font-size: 11px; color: var(--accent-fg); background: var(--accent-soft);
  border: 1px solid var(--accent-line); border-radius: 999px;
  padding: 0 8px; line-height: 18px;
}
.fd-fields {
  display: grid; grid-template-columns: 1fr 1fr; gap: 10px;
}
.fd-field { display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.fd-field-name { font-size: 11px; color: var(--text-3); }
.fd-tagline {
  display: inline-block; margin-right: 6px; padding: 0 8px;
  font-size: 11px; line-height: 18px; color: var(--accent-fg);
  background: var(--accent-soft); border: 1px solid var(--accent-line);
  border-radius: 999px;
}
</style>
