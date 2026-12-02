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

const props = defineProps({ caseId: { type: String, required: true } })
const emit = defineEmits(['back'])

const detail = ref(null)
const clauses = ref([])
const plans = ref([])
const activePlan = ref(null)
const planDirty = ref(false)
/**
 * 方案能不能改，**跟着推演走**（2026-11-22 改）。
 *
 * 之前是一个「编辑 / 完成」按钮，调解员的原话是：
 * 「你编辑了就得重新推演才生效，那我在这里改方案做什么」。
 * 对 —— 推演一开跑，这一版就锁住了，改条款没有任何意义。
 *
 * 所以：没开推演时一直可改，开跑之后锁死，点「重来」回到可改。
 * 按钮本身不需要了，状态就够。
 */
const editing = ref(true)

const editDialog = ref(false)
const editForm = ref(null)
const editSaving = ref(false)
const optionsOpen = ref(false)
const checkOpen = ref(false)
const lawOpen = ref(false)
/** 打开查法条弹窗时要落在哪一栏：statutes / cases */
const lawTab = ref('statutes')
const assistantOpen = ref(false)
/**
 * 助手会话。在同一个案子里反复开关助手 = 同一场会话；
 * 退出案子（点「← 案子列表」）就清掉，再进来是新的一场（2026-11-24 用户要求）。
 */
const assistantSession = ref('')
/** 调解员当前看的那场推演 —— 助手靠它找推荐方案 */
const activeNegId = ref('')

/** 当事人卡片默认只显示姓名 / 身份 / 底线；生活标签和底线提示点开才看 */
const expandedParty = ref({})
function hasPartyMore(p) {
  return !!(p.life_situation?.length || bottomHint(p.role))
}
function toggleParty(role) {
  expandedParty.value = { ...expandedParty.value, [role]: !expandedParty.value[role] }
}

/** 三步进度：写方案 → 开推演 → 看推荐方案（NegotiationPanel 上报） */
const negStage = ref('plan')
function onNegStage(s) { negStage.value = s }
const step = computed(() => {
  if (!clauses.value.length) return 1
  return negStage.value === 'done' ? 3 : 2
})

function backToList() {
  assistantSession.value = ''
  emit('back')
}

async function load() {
  const c = await api.getCase(props.caseId)
  detail.value = c
  const keep = activePlan.value?.plan_id
  plans.value = c.plans || []

  // ⚠️ **不自动选中最新版本**。
  // 自动选的话，一进案子就被默认用了某一版，顶部冒出一句「本次推演基于 v1」很莫名 ——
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
}

/** 起点选择里点「自己写」：清空方案桌，进入编辑。 */
function onWriteOwn(fromClauses) {
  clauses.value = fromClauses?.length
    ? fromClauses.map((c) => ({ clause_id: String(c.clause_id), text: c.text }))
    : [{ clause_id: '1', text: '' }]
  activePlan.value = null
  planDirty.value = true
  editing.value = true
  ElMessage.success('方案桌已就绪，写完点右边的「开始沙盘推演」')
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

/** 选中一份 AI 起草的方案 → 填进方案桌。**不落库**，开推演时才自动存一版。 */
function pickOption(o) {
  clauses.value = o.clauses.map((c) => ({ clause_id: String(c.clause_id), text: c.text }))
  activePlan.value = null      // 已经不是任何已存版本了
  planDirty.value = true
  ElMessage.success(`已填入「${o.label}」，可以直接改，点「开始沙盘推演」时自动存一版`)
}

// ── 底线写模糊了：就在那一行下面提醒，并给个能改的数 ─────────────────
//
// 原来是一开推演就弹一串警告，用户的原话是「这种词就是写在底线」——
// 提示离现场太远，看到的时候已经开跑了。现在落在当事人卡片里。

/** 这一方有没有「底线没写数字」的提示（规则在 Python，Java 随案子一起带过来） */
function bottomHint(role) {
  return (detail.value?.persona_hints || []).find((h) => h.role === role) || null
}

const suggestBusy = ref('')
/** role → {suggestion, why}，点过「让 AI 给个数」才有 */
const suggestions = ref({})

async function askNumber(role) {
  suggestBusy.value = role
  try {
    const r = await api.suggestBottomLine(props.caseId, role)
    suggestions.value = { ...suggestions.value, [role]: r }
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    suggestBusy.value = ''
  }
}

/** 不要这个建议，把这一行收回去 */
function dismiss(role) {
  const rest = { ...suggestions.value }
  delete rest[role]
  suggestions.value = rest
}

/** 采用建议：直接写进这一方的底线，走的是和「编辑案子」同一个接口 */
async function adoptNumber(role) {
  const s = suggestions.value[role]
  if (!s) return
  const parties = (detail.value.parties || []).map((p) =>
    p.role === role ? { ...p, bottom_line: s.suggestion } : p)
  try {
    await api.patchCase(props.caseId, { parties })
    await load()
    const rest = { ...suggestions.value }
    delete rest[role]
    suggestions.value = rest
    ElMessage.success('已写进底线')
  } catch (e) {
    ElMessage.error(e.message)
  }
}

// ── 推演开的头/重来：方案的编辑态跟着它走 ──────────────────────────
function onNegStarted() { editing.value = false }
function onNegReset() { editing.value = true }

/** 推演开始时服务端自动存的那一版，补进版本列表并选中它 */
function onPlanSaved(p) {
  const i = plans.value.findIndex((x) => x.plan_id === p.plan_id)
  if (i >= 0) plans.value[i] = p
  else plans.value.push(p)
  // ⚠️ 条款也要一起切过去，不能只换 activePlan。
  //    用推荐方案开下一场时，store 里存的是**推荐方案**，左边还停在旧版，
  //    「左边条款改过了」的提示会一直挂着（用户实测 2026-12-02）。
  selectPlan(p)
}

/**
 * 删掉一个历史版本。
 *
 * ⚠️ 两个约束：
 * 1. **推演跑着的时候不能删** —— 这一场谈的就是它，删了左边和右边就对不上
 * 2. 删的正好是当前选中的那版时，把方案桌一起清空 ——
 *    否则左边还留着十几条条款、但已经不属于任何版本，看着像没删干净
 */
async function deletePlan(p) {
  if (!editing.value) {
    ElMessage.warning('推演跑着的时候不能删版本，先点「重来」')
    return
  }
  try {
    await api.deletePlan(p.plan_id)
    plans.value = plans.value.filter((x) => x.plan_id !== p.plan_id)
    if (activePlan.value?.plan_id === p.plan_id) {
      activePlan.value = null
      clauses.value = []
      planDirty.value = false
    }
    ElMessage.success(`已删掉 v${p.version}`)
  } catch (e) {
    ElMessage.error(e.message)
  }
}

/**
 * 方案调整出来了：服务端已经存好新版，这里只要刷新列表并切过去。
 * 推演还停在旧版上 —— 上面的漂移提醒会告诉用户点「重来」。
 */
function onRevised(plan) {
  const i = plans.value.findIndex((p) => p.plan_id === plan.plan_id)
  if (i >= 0) plans.value[i] = plan
  else plans.value.push(plan)
  selectPlan(plan)
  ElMessage.success(`已存为 v${plan.version}，要用它再跑一场请点「重来」`)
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

watch(() => props.caseId, () => { assistantSession.value = ''; load() })
onMounted(load)
</script>

<template>
  <div class="wb">
    <div class="wb-hd">
      <el-button link @click="backToList">← 案子列表</el-button>
      <span class="wb-title">{{ detail?.title }}</span>
      <div class="wb-steps" aria-label="进度">
        <span class="wstep" :class="{ done: step > 1, active: step === 1 }">
          <i>1</i>写方案
        </span>
        <span class="warrow">→</span>
        <span class="wstep" :class="{ done: step > 2, active: step === 2 }">
          <i>2</i>开推演
        </span>
        <span class="warrow">→</span>
        <span class="wstep" :class="{ active: step === 3 }">
          <i>3</i>看推荐方案
        </span>
      </div>
      <div class="spacer" />
      <!-- 体检和查法条挪进助手之后，**得有个没开推演也能点开的入口** ——
           助手原来只挂在推演工具条里，而体检的价值恰恰是「不用跑推演就能查」 -->
      <el-button size="small" type="primary" plain @click="assistantOpen = true">
        解铃助手
      </el-button>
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
                <div v-if="p.bottom_line" class="cond">
                  <b>底线：</b>{{ p.bottom_line }}
                </div>
                <button v-if="hasPartyMore(p)" class="party-more" type="button"
                        @click="toggleParty(p.role)">
                  {{ expandedParty[p.role] ? '收起' : '展开生活 / 提示' }}
                </button>
                <template v-if="expandedParty[p.role]">
                  <div v-if="p.life_situation?.length" class="life-tags">
                    <el-tag v-for="t in p.life_situation" :key="t" size="small" effect="plain">{{ t }}</el-tag>
                  </div>
                  <!-- ⚠️ 底线没写具体数字时**就地问一句**（2026-11-22 用户要求）：
                       提示放在这一行下面，而不是开推演时弹窗 —— 那时候已经晚了。 -->
                  <div v-if="bottomHint(p.role)" class="cond-tip">
                    <template v-if="suggestions[p.role]">
                      <div class="cond-tip-hd">建议改成：</div>
                      <div class="cond-tip-num">{{ suggestions[p.role].suggestion }}</div>
                      <div class="cond-tip-why">{{ suggestions[p.role].why }}</div>
                      <div class="cond-tip-act">
                        <el-button size="small" type="primary" @click="adoptNumber(p.role)">采用</el-button>
                        <el-button size="small" text @click="dismiss(p.role)">不要</el-button>
                      </div>
                    </template>
                    <template v-else>
                      <span class="cond-tip-txt">
                        底线没写数字 —— AI 会按案情估一个，可能偏，建议你给个范围
                      </span>
                      <el-button size="small" text :loading="suggestBusy === p.role"
                                 @click="askNumber(p.role)">AI 估一个</el-button>
                      <el-button size="small" text @click="openEdit">自己写</el-button>
                    </template>
                  </div>
                </template>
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
              size="small" style="width: 150px"
              placeholder="没选版本"
              @update:model-value="(id) => selectPlan(plans.find((p) => p.plan_id === id))"
            >
              <el-option v-for="p in plans" :key="p.plan_id"
                         :label="`v${p.version}${p.note ? ' · ' + p.note : ''}`" :value="p.plan_id" />
            </el-select>
            <!-- 编辑态跟着推演走：没开推演就能改，开跑就锁死（见 script 里 editing 的注释） -->
            <div class="hd-actions">
              <!-- 「AI 出方案」删掉了（2026-11-24）：起点区已经有「自动生成」，
                   同一个功能两个入口，方案区这个还容易让人以为要重来一次 -->
              <el-button v-if="editing" size="small" @click="addClause">+</el-button>
              <el-button v-if="activePlan" size="small" type="danger" plain
                         @click="deletePlan(activePlan)">删掉这一版</el-button>
            </div>
          </div>
          <div class="panel-bd">
            <ClauseCard
              v-for="(c, i) in clauses" :key="c.clause_id" :clause="c"
              :editable="editing" @update:text="(t) => onEditText(i, t)"
              @remove="removeClause(i)"
            />
            <div v-if="!clauses.length" class="hint">
              还没有方案 —— 在右边「沙盘推演」里点「自动生成」或「手动生成」
            </div>
          </div>
        </div>
      </section>

      <!-- 右：沙盘推演 -->
      <section class="col col-main">
        <div class="panel" style="flex: 1; display: flex; flex-direction: column; min-height: 0">
          <div class="panel-hd">
            沙盘推演
            <span class="sub">双方围绕这份方案来回谈，每轮之间你可以改角色设定</span>
          </div>
          <!-- ⚠️ 这里不能自己滚 —— 滚动必须交给 NegotiationPanel 内部，
               否则「本次推演基于 v3」和「下一轮」会随着对话一起滚走 -->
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
              @started="onNegStarted"
              @reset="onNegReset"
              @plan-saved="onPlanSaved"
              @active="activeNegId = $event"
              @stage="onNegStage"
            />
          </div>
        </div>
      </section>
    </div>

    <PlanOptionsDialog v-model="optionsOpen" :case-id="caseId" @pick="pickOption" />
    <PlanCheckDialog v-model="checkOpen" :case-id="caseId" :clauses="clauses" />
    <LawSearchDialog v-model="lawOpen" :case-id="caseId" :clauses="clauses"
                     :summary="detail?.summary || ''" :initial-tab="lawTab" />
    <AssistantPanel v-model="assistantOpen" :case-id="caseId" :neg-id="activeNegId"
                    v-model:session-id="assistantSession"
                    @open-check="assistantOpen = false; checkOpen = true"
                    @open-law="assistantOpen = false; lawTab = 'statutes'; lawOpen = true"
                    @open-cases="assistantOpen = false; lawTab = 'cases'; lawOpen = true" />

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
.wb-title {
  font-family: var(--font-serif);
  font-weight: 600; font-size: 17px; letter-spacing: 0.3px;
}
.wb-steps {
  display: flex; align-items: center; gap: 4px;
  font-size: 12px; color: var(--text-3);
}
.wstep {
  display: inline-flex; align-items: center; gap: 5px;
  padding: 2px 8px; border-radius: 999px; white-space: nowrap;
}
.wstep i {
  font-style: normal; width: 16px; height: 16px; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--border); color: var(--text-3);
  font-size: 10px; font-weight: 600;
}
.wstep.active { background: var(--accent-soft); color: var(--accent-fg); font-weight: 600; }
.wstep.active i { background: var(--accent); color: #fff; }
.wstep.done { color: var(--text-2); }
.wstep.done i { background: var(--ok-soft); color: var(--ok-fg); }
.warrow { color: var(--border); }
.spacer { flex: 1; }
.board2 {
  flex: 1; display: grid; grid-template-columns: 340px minmax(0, 1fr);
  gap: 14px; padding: 14px; overflow: hidden; min-height: 0;
}
.col { display: flex; flex-direction: column; gap: 24px; overflow-y: auto; min-height: 0; }
.col-main { overflow: hidden; }
.neg-host { flex: 1; min-height: 0; display: flex; }
.life-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; }
.hd-actions { display: flex; gap: 8px; margin-left: auto; }
@media (max-width: 1100px) {
  .board2 { grid-template-columns: 1fr; overflow-y: auto; }
  .col { overflow: visible; }
  .wb-steps { display: none; }
}

</style>
