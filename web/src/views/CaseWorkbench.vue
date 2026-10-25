<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import CaseForm from '../components/CaseForm.vue'
import ClauseCard from '../components/ClauseCard.vue'
import NegotiationPanel from '../components/NegotiationPanel.vue'
import TranslateDialog from '../components/TranslateDialog.vue'

const props = defineProps({ caseId: { type: String, required: true } })
const emit = defineEmits(['back'])

const detail = ref(null)
const clauses = ref([])
const plans = ref([])
const activePlan = ref(null)
const planDirty = ref(false)
const editing = ref(false)
const saving = ref(false)

const editDialog = ref(false)
const editForm = ref(null)
const editSaving = ref(false)
const translateOpen = ref(false)

async function load() {
  const c = await api.getCase(props.caseId)
  detail.value = c
  plans.value = c.plans || []
  const latest = plans.value[plans.value.length - 1]
  if (latest) selectPlan(latest)
  else clauses.value = [{ clause_id: '1', text: '' }]
}

function selectPlan(p) {
  activePlan.value = p
  clauses.value = p.clauses.map((x) => ({ ...x }))
  planDirty.value = false
}

function onEditText(i, text) {
  clauses.value[i].text = text
  planDirty.value = true
}

function addClause() {
  const used = clauses.value.map((c) => Number(c.clause_id)).filter((n) => !isNaN(n))
  clauses.value.push({ clause_id: String((used.length ? Math.max(...used) : 0) + 1), text: '' })
  planDirty.value = true
}
function removeClause(i) {
  clauses.value.splice(i, 1)
  planDirty.value = true
}

async function saveVersion() {
  saving.value = true
  try {
    const p = await api.createPlan(props.caseId, clauses.value, '')
    plans.value.push(p)
    activePlan.value = p
    planDirty.value = false
    ElMessage.success(`已存为 v${p.version}`)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

function openEdit() {
  editForm.value = JSON.parse(JSON.stringify({
    title: detail.value.title,
    summary: detail.value.summary,
    parties: detail.value.parties,
  }))
  editDialog.value = true
}

async function saveEdit() {
  if (!editForm.value.title.trim()) return ElMessage.warning('案子得有个名字')
  editSaving.value = true
  try {
    await api.patchCase(props.caseId, {
      title: editForm.value.title.trim(),
      summary: editForm.value.summary.trim(),
      parties: editForm.value.parties.map((p) => ({ ...p, name: p.name.trim() })),
    })
    editDialog.value = false
    ElMessage.success('改好了')
    await load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    editSaving.value = false
  }
}

watch(() => props.caseId, load)
onMounted(load)
</script>

<template>
  <div class="wb">
    <div class="wb-hd">
      <el-button link @click="emit('back')">← 案子列表</el-button>
      <span class="wb-title">{{ detail?.title }}</span>
      <div class="spacer" />
      <el-button size="small" @click="translateOpen = true">翻译一句话</el-button>
      <el-button size="small" @click="openEdit">编辑案子</el-button>
    </div>

    <div class="board2">
      <!-- 左：案情 / 当事人 / 方案 -->
      <section class="col">
        <div class="panel">
          <div class="panel-hd">案情</div>
          <div class="panel-bd"><div class="summary">{{ detail?.summary }}</div></div>
        </div>

        <div class="panel">
          <div class="panel-hd">当事人</div>
          <div class="panel-bd">
            <div v-for="p in detail?.parties || []" :key="p.role" class="party">
              <div class="party-role">{{ p.role }}</div>
              <div class="party-body">
                <div class="party-name">{{ p.name }}</div>
                <div class="party-pos">{{ p.position }}</div>
                <div v-if="p.life_situation?.length" class="life-tags">
                  <el-tag v-for="t in p.life_situation" :key="t" size="small" effect="plain">{{ t }}</el-tag>
                </div>
                <div v-if="p.bottom_line" class="cond">
                  <b>底线（仅你可见）：</b>{{ p.bottom_line }}
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="panel">
          <div class="panel-hd">
            方案
            <el-select
              v-if="plans.length"
              :model-value="activePlan?.plan_id"
              size="small" style="width: 130px"
              @update:model-value="(id) => selectPlan(plans.find((p) => p.plan_id === id))"
            >
              <el-option v-for="p in plans" :key="p.plan_id"
                         :label="`v${p.version}${p.note ? ' · ' + p.note : ''}`" :value="p.plan_id" />
            </el-select>
            <span v-if="planDirty" class="hint" style="color: var(--warn)">· 未保存</span>
            <div class="spacer" />
            <el-button size="small" @click="editing = !editing">{{ editing ? '完成' : '编辑' }}</el-button>
            <el-button v-if="editing" size="small" @click="addClause">+</el-button>
            <el-button v-if="editing && planDirty" size="small" type="success"
                       :loading="saving" @click="saveVersion">存为版本</el-button>
          </div>
          <div class="panel-bd">
            <ClauseCard
              v-for="(c, i) in clauses" :key="c.clause_id" :clause="c"
              :editable="editing" @update:text="(t) => onEditText(i, t)"
              @remove="removeClause(i)"
            />
            <div v-if="!clauses.length" class="hint">还没有条款</div>
          </div>
        </div>
      </section>

      <!-- 右：对抗预演 -->
      <section class="col col-main">
        <div class="panel" style="flex: 1; display: flex; flex-direction: column; min-height: 0">
          <div class="panel-hd">
            对抗预演
            <span class="sub">双方围绕这份方案来回谈，每轮之间你可以改人设</span>
          </div>
          <div style="flex: 1; overflow-y: auto; min-height: 0">
            <NegotiationPanel
              v-if="detail"
              :case-id="caseId"
              :clauses="clauses"
              :parties="detail.parties"
            />
          </div>
        </div>
      </section>
    </div>

    <TranslateDialog v-model="translateOpen" :case-id="caseId" :parties="detail?.parties || []" />

    <el-dialog v-model="editDialog" title="编辑案子" width="660px" :close-on-click-modal="false">
      <CaseForm v-if="editForm" v-model="editForm" allow-remove-party />
      <template #footer>
        <el-button @click="editDialog = false">取消</el-button>
        <el-button type="primary" :loading="editSaving" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.wb { display: flex; flex-direction: column; height: 100%; min-height: 0; }
.wb-hd {
  display: flex; align-items: center; gap: 12px;
  padding: 8px 20px; background: var(--panel);
  border-bottom: 1px solid var(--border);
}
.wb-title { font-weight: 600; font-size: 15px; }
.spacer { flex: 1; }
.board2 {
  flex: 1; display: grid; grid-template-columns: 380px 1fr;
  gap: 14px; padding: 14px; overflow: hidden; min-height: 0;
}
.col { display: flex; flex-direction: column; gap: 12px; overflow-y: auto; min-height: 0; }
.col-main { overflow: hidden; }
.life-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
@media (max-width: 1100px) {
  .board2 { grid-template-columns: 1fr; overflow-y: auto; }
  .col { overflow: visible; }
}
</style>
