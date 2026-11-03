<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import CaseForm from '../components/CaseForm.vue'
import ClauseCard from '../components/ClauseCard.vue'
import NegotiationPanel from '../components/NegotiationPanel.vue'
import PlanCheckDialog from '../components/PlanCheckDialog.vue'
import LawSearchDialog from '../components/LawSearchDialog.vue'
import AssistantPanel from '../components/AssistantPanel.vue'
import PlanOptionsDialog from '../components/PlanOptionsDialog.vue'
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
const optionsOpen = ref(false)
const checkOpen = ref(false)
const lawOpen = ref(false)
const assistantOpen = ref(false)

async function load() {
  const c = await api.getCase(props.caseId)
  detail.value = c
  const keep = activePlan.value?.plan_id
  plans.value = c.plans || []

  // ⚠️ **不自动选中最新版本**。
  // 自动选的话，一进案子就被默认用了某一版，顶部冒出一句「本次预演基于 v1」很莫名 ——
  // 起点必须由调解员自己定。刷新时（改完案子信息）保留原来选的那个。
  const restored = keep ? plans.value.find((p) => p.plan_id === keep) : null
  if (restored) selectPlan(restored)
}

function selectPlan(p) {
  activePlan.value = p
  clauses.value = p.clauses.map((x) => ({ ...x }))
  planDirty.value = false
}

/** 起点选择里点了某个已存版本 */
function onPickPlan(p) {
  selectPlan(p)
  editing.value = false
}

/** 起点选择里点「自己写」：清空方案桌，进入编辑。 */
function onWriteOwn(fromClauses) {
  clauses.value = fromClauses?.length
    ? fromClauses.map((c) => ({ clause_id: String(c.clause_id), text: c.text }))
    : [{ clause_id: '1', text: '' }]
  activePlan.value = null
  planDirty.value = true
  editing.value = true
  ElMessage.success('方案桌已就绪，写完点右边的「开始对抗预演」')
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

/** 选中一份 AI 起草的方案 → 填进方案桌。**不落库**，还是草稿。 */
function pickOption(o) {
  clauses.value = o.clauses.map((c) => ({ clause_id: String(c.clause_id), text: c.text }))
  activePlan.value = null      // 已经不是任何已存版本了
  planDirty.value = true
  editing.value = true
  ElMessage.success(`已填入「${o.label}」，记得点「存为版本」`)
}

/**
 * 方案调整出来了：服务端已经存好新版，这里只要刷新列表并切过去。
 * 预演还停在旧版上 —— 上面的漂移提醒会告诉用户点「重来」。
 */
function onRevised(plan) {
  const i = plans.value.findIndex((p) => p.plan_id === plan.plan_id)
  if (i >= 0) plans.value[i] = plan
  else plans.value.push(plan)
  selectPlan(plan)
  ElMessage.success(`已存为 v${plan.version}，要用它再跑一场请点「重来」`)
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
            <span class="ph-title">方案</span>
            <el-select
              v-if="plans.length"
              :model-value="activePlan?.plan_id"
              size="small" style="width: 130px"
              placeholder="草稿"
              @update:model-value="(id) => selectPlan(plans.find((p) => p.plan_id === id))"
            >
              <el-option v-for="p in plans" :key="p.plan_id"
                         :label="`v${p.version}${p.note ? ' · ' + p.note : ''}`" :value="p.plan_id" />
            </el-select>
            <span v-if="planDirty" class="hint" style="color: var(--warn)">· 未保存</span>
            <!-- 放不下时整组一起换行，不然「存为版本」会孤零零掉到下一行左边 -->
            <div class="hd-actions">
              <el-button size="small" :disabled="!clauses.length" @click="checkOpen = true">
                体检
              </el-button>
              <el-button size="small" @click="lawOpen = true">查法条</el-button>
              <el-button size="small" @click="optionsOpen = true">AI 出方案</el-button>
              <el-button size="small" @click="editing = !editing">{{ editing ? '完成' : '编辑' }}</el-button>
              <el-button v-if="editing" size="small" @click="addClause">+</el-button>
              <el-button v-if="editing && planDirty" size="small" type="success"
                         :loading="saving" @click="saveVersion">存为版本</el-button>
            </div>
          </div>
          <div class="panel-bd">
            <ClauseCard
              v-for="(c, i) in clauses" :key="c.clause_id" :clause="c"
              :editable="editing" @update:text="(t) => onEditText(i, t)"
              @remove="removeClause(i)"
            />
            <div v-if="!clauses.length" class="hint">
              还没定起点 —— 在右边「对抗预演」里选一份：AI 起草、自己写，或用已存版本
            </div>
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
          <!-- ⚠️ 这里不能自己滚 —— 滚动必须交给 NegotiationPanel 内部，
               否则「本次预演基于 v3」和「下一轮」会随着对话一起滚走 -->
          <div class="neg-host">
            <NegotiationPanel
              v-if="detail"
              :case-id="caseId"
              :clauses="clauses"
              :plan-id="activePlan?.plan_id || null"
              :plans="plans"
              :plan-dirty="planDirty"
              :parties="detail.parties"
              @revised="onRevised"
              @pick-plan="onPickPlan"
              @ask-options="optionsOpen = true"
              @write-own="onWriteOwn"
            />
          </div>
        </div>
      </section>
    </div>

    <TranslateDialog v-model="translateOpen" :case-id="caseId" :parties="detail?.parties || []" />
    <PlanOptionsDialog v-model="optionsOpen" :case-id="caseId" @pick="pickOption" />
    <PlanCheckDialog v-model="checkOpen" :case-id="caseId" :clauses="clauses" />
    <LawSearchDialog v-model="lawOpen" :case-id="caseId" :clauses="clauses" />
    <AssistantPanel v-model="assistantOpen" :case-id="caseId" />

    <!-- 悬浮问助手：不占版面，随叫随到 -->
    <div class="assistant-fab" title="问助手：讲清提示、卡住了给个方向" @click="assistantOpen = true">
      问助手
    </div>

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
.neg-host { flex: 1; min-height: 0; display: flex; }
.life-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.hd-actions { display: flex; gap: 8px; margin-left: auto; }
@media (max-width: 1100px) {
  .board2 { grid-template-columns: 1fr; overflow-y: auto; }
  .col { overflow: visible; }
}

/* 悬浮「问助手」。放右下角，避开主舞台 —— 它是随叫随到的旁路，不是主流程 */
.assistant-fab {
  position: fixed; right: 22px; bottom: 22px; z-index: 20;
  padding: 10px 16px; border-radius: 22px;
  background: var(--accent); color: #fff; font-size: 13px; cursor: pointer;
  box-shadow: 0 6px 18px rgba(0, 0, 0, .18);
  transition: transform .15s;
}
.assistant-fab:hover { transform: translateY(-2px); }
</style>
