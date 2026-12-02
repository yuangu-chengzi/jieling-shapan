<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'
import CaseForm from '../components/CaseForm.vue'
import AssistantPanel from '../components/AssistantPanel.vue'

const emit = defineEmits(['open'])
const cases = ref([])
const loading = ref(true)
const dialog = ref(false)
const saving = ref(false)
const editDialog = ref(false)
const editForm = ref(null)
const editSaving = ref(false)
/**
 * 主页的助手：**没有案子**（2026-11-22 用户要求）。
 * 用户有时候只是想问个通用问题，不该逼他先开一个案子。
 */
const assistantOpen = ref(false)
/** 主页助手的会话：这一页里常驻，页面刷新才换 */
const assistantSession = ref('')

const blank = () => ({
  title: '',
  summary: '',
  parties: [
    { role: '甲方', name: '', position: '', bottom_line: '', life_situation: [], notes: '' },
    { role: '乙方', name: '', position: '', bottom_line: '', life_situation: [], notes: '' },
  ],
})
const form = reactive(blank())

async function load() {
  loading.value = true
  try {
    const { cases: list } = await api.listCases()
    cases.value = list
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

/** 助手建好案子：刷新列表并直接进去 */
async function onCaseCreated(id) {
  assistantOpen.value = false
  await load()
  emit('open', id)
}

function openCreate() {
  Object.assign(form, blank())
  dialog.value = true
}

async function submit() {
  if (!form.title.trim()) return ElMessage.warning('案子得有个名字')
  if (form.parties.some((p) => !p.name.trim())) return ElMessage.warning('当事人不能留空')
  saving.value = true
  try {
    const { case_id } = await api.createCase({
      title: form.title.trim(),
      summary: form.summary.trim(),
      parties: form.parties.map((p) => ({ ...p, name: p.name.trim() })),
    })
    dialog.value = false
    ElMessage.success('建好了')
    await load()
    emit('open', case_id)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = false
  }
}

const editId = ref('')

function openEdit(c) {
  // 深拷贝，改到一半点取消不能污染列表数据
  editId.value = c.case_id
  editForm.value = JSON.parse(JSON.stringify({
    title: c.title,
    summary: c.summary,
    parties: c.parties,
  }))
  editDialog.value = true
}

async function saveEdit() {
  if (!editForm.value.title.trim()) return ElMessage.warning('案子得有个名字')
  if (editForm.value.parties.some((p) => !p.name.trim()))
    return ElMessage.warning('当事人不能留空')
  editSaving.value = true
  try {
    await api.patchCase(editId.value, {
      title: editForm.value.title.trim(),
      summary: editForm.value.summary.trim(),
      parties: editForm.value.parties.map((p) => ({ ...p, name: p.name.trim() })),
    })
    editDialog.value = false
    ElMessage.success('改好了')
    load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    editSaving.value = false
  }
}

async function remove(c) {
  try {
    await ElMessageBox.confirm(
      `删掉「${c.title}」？它的方案版本和推演记录会一起删掉，不能恢复。`,
      '确认删除',
      { type: 'warning', confirmButtonText: '删掉', cancelButtonText: '算了' }
    )
  } catch {
    return
  }
  try {
    await api.deleteCase(c.case_id)
    ElMessage.success('删了')
    load()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

onMounted(load)
</script>

<template>
  <div class="list-page">
    <div class="list-hd">
      <div>
        <div class="list-title">案子</div>
        <div class="hint">每个案子可以存多个方案版本，每次推演都会记下来</div>
      </div>
      <div class="hd-btns">
        <el-button @click="assistantOpen = true">解铃助手</el-button>
        <el-button type="primary" @click="openCreate">新建案子</el-button>
      </div>
    </div>

    <div v-if="loading" class="empty" style="padding: 60px">加载中…</div>

    <div v-else-if="!cases.length" class="empty" style="padding: 60px">
      <div style="font-size: 32px; opacity: 0.2">◫</div>
      <div>还没有案子。点右上角「新建案子」开始。</div>
    </div>

    <div v-else class="case-grid">
      <div v-for="c in cases" :key="c.case_id" class="case-card" @click="emit('open', c.case_id)">
        <div class="case-card-hd">
          <span class="case-card-title">{{ c.title }}</span>
          <el-tag v-if="c.run_count" size="small" type="info" effect="plain">
            {{ c.run_count }} 次推演
          </el-tag>
          <el-tag v-else size="small" type="info" effect="plain">还没跑过</el-tag>
        </div>
        <div class="case-card-body">{{ c.summary || '（没有摘要）' }}</div>
        <div class="case-card-ft">
          <span class="hint">{{ c.parties.map((p) => p.name).join(' / ') }}</span>
          <span @click.stop>
            <el-button link type="primary" size="small" @click="openEdit(c)">编辑</el-button>
            <el-button link type="danger" size="small" @click="remove(c)">删除</el-button>
          </span>
        </div>
      </div>
    </div>

    <!-- 没有案子的助手：只回答通用问题，会话列表里按时间标 -->
    <AssistantPanel v-model="assistantOpen" v-model:session-id="assistantSession"
                    @case-created="onCaseCreated" />

    <el-dialog v-model="dialog" title="新建案子" width="660px" :close-on-click-modal="false">
      <CaseForm v-model="form" allow-remove-party />
      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">建好</el-button>
      </template>
    </el-dialog>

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
.hd-btns { display: flex; gap: 8px; }
.list-page {
  height: 100%;
  overflow-y: auto;
  padding: 20px 24px;
}
.list-hd {
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  margin-bottom: 18px;
}
.list-title {
  font-family: var(--font-serif);
  font-size: 22px; font-weight: 600; letter-spacing: 0.5px;
}
.case-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: 14px;
}
.case-card {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 14px 16px;
  cursor: pointer;
  transition: border-color 0.15s, transform 0.15s;
}
.case-card:hover {
  border-color: var(--accent);
  transform: translateY(-1px);
}
.case-card-hd {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.case-card-title { font-weight: 600; font-size: 15px; }
.case-card-body {
  color: var(--text-2);
  font-size: 13px;
  line-height: 1.7;
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
  min-height: 66px;
}
.case-card-ft {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 10px;
  padding-top: 10px;
  border-top: 1px dashed var(--border);
}
</style>
