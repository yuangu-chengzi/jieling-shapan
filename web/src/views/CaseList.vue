<script setup>
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { api } from '../api'

const emit = defineEmits(['open'])
const cases = ref([])
const loading = ref(true)
const dialog = ref(false)
const saving = ref(false)

// 生活状况会并进人设喂给模型 —— 夜班、老人同住、孩子备考，
// 这些直接决定当事人能让到哪一步。也可以自己填。
const LIFE_OPTIONS = [
  '上班族', '倒班/夜班', '退休', '全职在家', '独居', '与老人同住',
  '有学龄孩子', '经济困难', '长期患病', '做小生意', '租客', '房东',
]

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

async function remove(c) {
  try {
    await ElMessageBox.confirm(
      `删掉「${c.title}」？它的方案版本和预演记录会一起删掉，不能恢复。`,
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
        <div class="hint">每个案子可以存多个方案版本，每次预演都会记下来</div>
      </div>
      <el-button type="primary" @click="openCreate">新建案子</el-button>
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
            {{ c.run_count }} 次预演
          </el-tag>
          <el-tag v-else size="small" type="info" effect="plain">还没跑过</el-tag>
        </div>
        <div class="case-card-body">{{ c.summary || '（没有摘要）' }}</div>
        <div class="case-card-ft">
          <span class="hint">{{ c.parties.map((p) => p.name).join(' / ') }}</span>
          <el-button link type="danger" size="small" @click.stop="remove(c)">删除</el-button>
        </div>
      </div>
    </div>

    <el-dialog v-model="dialog" title="新建案子" width="640px" :close-on-click-modal="false">
      <el-form label-width="76px" label-position="right">
        <el-form-item label="案子名">
          <el-input v-model="form.title" placeholder="比如：楼上漏水赔偿" maxlength="40" />
        </el-form-item>
        <el-form-item label="案情">
          <el-input
            v-model="form.summary"
            type="textarea"
            :autosize="{ minRows: 3, maxRows: 8 }"
            placeholder="谁和谁、因为什么、现在到什么程度了"
          />
        </el-form-item>

        <div class="hint" style="margin: 6px 0 10px">
          当事人。**「底线」是你自己的判断，不会给对方 agent 看到**——
          但它是预演能不能准的关键，别空着。
        </div>

        <div v-for="(p, i) in form.parties" :key="i" class="party-form">
          <div class="party-form-hd">第 {{ i + 1 }} 方</div>
          <el-form-item label="身份">
            <el-input v-model="p.role" style="width: 120px" />
            <el-input v-model="p.name" placeholder="姓名" style="width: 140px; margin-left: 8px" />
          </el-form-item>
          <el-form-item label="公开立场">
            <el-input v-model="p.position" placeholder="他在桌上会说的话" />
          </el-form-item>
          <el-form-item label="底线">
            <el-input v-model="p.bottom_line" placeholder="你判断他最多能让到哪" />
          </el-form-item>
          <el-form-item label="生活状况">
            <el-select
              v-model="p.life_situation"
              multiple
              filterable
              allow-create
              default-first-option
              :reserve-keyword="false"
              placeholder="可选；也可以自己打。这些会并进人设"
              style="width: 100%"
            >
              <el-option v-for="o in LIFE_OPTIONS" :key="o" :label="o" :value="o" />
            </el-select>
          </el-form-item>
        </div>
      </el-form>

      <template #footer>
        <el-button @click="dialog = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submit">建好</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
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
.list-title { font-size: 18px; font-weight: 600; }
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
.party-form {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 10px 12px 0;
  margin-bottom: 10px;
  background: #fafbfc;
}
.party-form-hd {
  font-size: 12px;
  color: var(--text-3);
  margin-bottom: 6px;
}
</style>
