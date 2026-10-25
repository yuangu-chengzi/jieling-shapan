<script setup>
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'

const props = defineProps({
  caseId: { type: String, required: true },
  clauses: { type: Array, required: true },
  parties: { type: Array, default: () => [] },
})

const neg = ref(null)
const busy = ref(false)
const error = ref('')
const roundLimit = ref(6)

const editDialog = ref(false)
const editForm = reactive({ role: '', name: '', position: '', bottom_line: '', notes: '' })

const turns = computed(() => neg.value?.turns || [])
const personas = computed(() => neg.value?.personas || {})
const rec = computed(() => neg.value?.recommendation || null)
const done = computed(() => neg.value?.status === 'done')
const canStep = computed(() =>
  neg.value && !done.value && turns.value.length < neg.value.max_rounds)

const roleCls = (speaker) => (Object.keys(personas.value)[0] === speaker ? 'bubble-a' : 'bubble-b')

async function start() {
  busy.value = true
  error.value = ''
  try {
    neg.value = await api.createNegotiation(
      props.caseId,
      props.clauses.map((c) => ({ clause_id: c.clause_id, text: c.text })),
      roundLimit.value)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function step() {
  if (!neg.value) return
  busy.value = true
  error.value = ''
  try {
    const next = await api.stepNegotiation(neg.value.neg_id)
    neg.value = next
    if (next.warning) ElMessage.warning(next.warning)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function finish() {
  if (!neg.value) return
  busy.value = true
  error.value = ''
  try {
    neg.value = await api.finishNegotiation(neg.value.neg_id)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

function openEdit(role) {
  const p = personas.value[role]
  if (!p) return
  Object.assign(editForm, {
    role, name: p.name, position: p.position || '',
    bottom_line: p.bottom_line || '', notes: p.notes || '',
  })
  editDialog.value = true
}

async function saveEdit() {
  busy.value = true
  try {
    neg.value = await api.updatePersona(neg.value.neg_id, {
      role: editForm.role,
      position: editForm.position,
      bottom_line: editForm.bottom_line,
      notes: editForm.notes,
    })
    editDialog.value = false
    ElMessage.success('人设已更新，下一轮生效')
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    busy.value = false
  }
}

function reset() {
  neg.value = null
  error.value = ''
}
</script>

<template>
  <div class="neg">
    <!-- 控制条 -->
    <div class="neg-bar">
      <template v-if="!neg">
        <span class="hint">轮数</span>
        <el-input-number v-model="roundLimit" :min="2" :max="12" size="small" style="width: 100px" />
        <el-button type="primary" :loading="busy" @click="start">开始对抗预演</el-button>
        <span class="hint">两名当事人将就这份方案来回谈，每轮结束你都可以改人设</span>
      </template>
      <template v-else>
        <span class="hint">
          第 {{ turns.length }} / {{ neg.max_rounds }} 轮
        </span>
        <el-button type="primary" :loading="busy" :disabled="!canStep" @click="step">
          下一轮（{{ personas[turns.length % 2 === 0 ? Object.keys(personas)[0] : Object.keys(personas)[1]]?.name || '…' }}说话）
        </el-button>
        <el-button :loading="busy" :disabled="!turns.length || done" @click="finish">
          出推荐方案
        </el-button>
        <div class="spacer" />
        <el-button size="small" :disabled="busy" @click="reset">重来</el-button>
      </template>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon
              style="margin: 0 14px 10px" />

    <!-- 人设 -->
    <div v-if="neg" class="personas">
      <div v-for="(p, role) in personas" :key="role" class="persona" @click="openEdit(role)">
        <div class="persona-hd">
          <span class="p-role">{{ role }}</span>
          <span class="p-name">{{ p.name }}</span>
          <span class="p-edit">改人设</span>
        </div>
        <div class="p-pos">{{ p.position }}</div>
        <div class="p-bottom"><b>底线</b> {{ p.bottom_line }}</div>
      </div>
    </div>

    <!-- 对话 -->
    <div v-if="neg" class="chat">
      <div v-if="!turns.length" class="empty" style="padding: 40px">
        还没开始。点「下一轮」让第一位当事人说话。
      </div>
      <div v-for="t in turns" :key="t.round_no" class="turn">
        <div class="turn-hd">
          <span class="badge">第 {{ t.round_no }} 轮</span>
          <span class="turn-who">{{ t.speaker }}</span>
        </div>
        <div class="bubble" :class="roleCls(t.speaker)">{{ t.speech }}</div>
        <div class="turn-inner">
          <span v-if="t.conceded && t.conceded !== '无'"><b>让步</b> {{ t.conceded }}</span>
          <span v-if="t.acceptable_if && t.acceptable_if !== '还不能'">
            <b>可接受</b> {{ t.acceptable_if }}
          </span>
          <span v-if="t.probing"><b>试探</b> {{ t.probing }}</span>
        </div>
      </div>
    </div>

    <!-- 推荐方案 -->
    <div v-if="rec" class="rec">
      <div class="rec-hd">推荐方案</div>
      <ol class="rec-plan">
        <li v-for="c in rec.plan" :key="c.clause_id">{{ c.text }}</li>
      </ol>
      <div class="rec-why"><b>为什么</b> {{ rec.why }}</div>

      <div v-if="rec.zopa?.length" class="rec-sub">逐争点接受区间</div>
      <table v-if="rec.zopa?.length" class="zopa">
        <thead><tr><th>争点</th><th>甲方最低</th><th>乙方最多</th><th>重合</th></tr></thead>
        <tbody>
          <tr v-for="(z, i) in rec.zopa" :key="i">
            <td>{{ z.issue }}</td><td>{{ z.a_needs }}</td><td>{{ z.b_offers }}</td>
            <td><span :class="['ov', z.overlap === '有' ? 'ov-ok' : z.overlap === '没有' ? 'ov-bad' : 'ov-warn']">{{ z.overlap }}</span></td>
          </tr>
        </tbody>
      </table>

      <div v-if="rec.unresolved?.length" class="rec-sub">还没解决的</div>
      <ul v-if="rec.unresolved?.length" class="unresolved">
        <li v-for="(u, i) in rec.unresolved" :key="i">{{ u }}</li>
      </ul>

      <div class="rec-next"><b>下一步</b> {{ rec.next_move }}</div>
    </div>

    <!-- 改人设弹窗 -->
    <el-dialog v-model="editDialog" :title="`改人设 · ${editForm.name}`" width="560px">
      <el-form label-width="80px">
        <el-form-item label="公开立场">
          <el-input v-model="editForm.position" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" />
        </el-form-item>
        <el-form-item label="私密底线">
          <el-input v-model="editForm.bottom_line" type="textarea" :autosize="{ minRows: 2, maxRows: 4 }" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="editForm.notes" placeholder="性格、顾虑、两家恩怨" />
        </el-form-item>
      </el-form>
      <div class="hint">
        改完立刻生效，影响下一轮。已经说过的话不会变 —— 那是历史。
      </div>
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.neg { display: flex; flex-direction: column; min-height: 0; }
.neg-bar {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 14px; border-bottom: 1px solid var(--border);
  flex-wrap: wrap;
}
.spacer { flex: 1; }

.personas { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; padding: 12px 14px; }
.persona {
  border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px;
  background: #fafbfc; cursor: pointer; transition: border-color .15s;
}
.persona:hover { border-color: var(--accent); }
.persona-hd { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.p-role {
  font-size: 11px; background: var(--accent-soft); color: var(--accent);
  padding: 1px 6px; border-radius: 4px;
}
.p-name { font-weight: 600; }
.p-edit { margin-left: auto; font-size: 12px; color: var(--accent); }
.p-pos { font-size: 13px; color: var(--text-2); line-height: 1.6; }
.p-bottom { font-size: 12px; color: var(--text-3); margin-top: 4px; }
.p-bottom b { color: var(--warn); }

.chat { padding: 4px 14px 14px; }
.turn { margin-bottom: 14px; }
.turn-hd { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.badge {
  font-size: 11px; color: var(--text-3);
  background: var(--bg); padding: 1px 6px; border-radius: 4px;
}
.turn-who { font-weight: 600; font-size: 13px; }
.bubble {
  padding: 10px 12px; border-radius: 10px; font-size: 14px; line-height: 1.75;
  max-width: 92%;
}
.bubble-a { background: var(--accent-soft); }
.bubble-b { background: #f3f4f6; }
.turn-inner {
  display: flex; flex-wrap: wrap; gap: 12px;
  margin-top: 6px; font-size: 12px; color: var(--text-3);
}
.turn-inner b { color: var(--text-2); }

.rec {
  margin: 0 14px 16px; padding: 14px;
  background: var(--panel); border: 1px solid var(--accent);
  border-radius: var(--radius);
}
.rec-hd { font-weight: 600; font-size: 15px; margin-bottom: 10px; color: var(--accent); }
.rec-plan { margin: 0 0 12px; padding-left: 20px; line-height: 1.9; }
.rec-why {
  background: var(--bg); padding: 10px 12px; border-radius: 8px;
  font-size: 13px; line-height: 1.7; color: var(--text-2);
}
.rec-why b { color: var(--text); margin-right: 6px; }
.rec-sub { font-size: 12px; color: var(--text-3); margin: 14px 0 6px; }
.zopa { width: 100%; border-collapse: collapse; font-size: 12px; }
.zopa th, .zopa td { border: 1px solid var(--border); padding: 6px 8px; text-align: left; }
.zopa th { background: #fafbfc; font-weight: 600; color: var(--text-2); }
.ov { padding: 1px 8px; border-radius: 20px; font-size: 11px; }
.ov-ok { background: var(--ok-soft); color: var(--ok); }
.ov-warn { background: var(--warn-soft); color: var(--warn); }
.ov-bad { background: var(--bad-soft); color: var(--bad); }
.unresolved { margin: 0; padding-left: 20px; font-size: 13px; color: var(--text-2); line-height: 1.8; }
.rec-next {
  margin-top: 14px; padding: 10px 12px; background: var(--accent-soft);
  border-radius: 8px; font-size: 13px; line-height: 1.7;
}
.rec-next b { color: var(--accent); margin-right: 6px; }
</style>
