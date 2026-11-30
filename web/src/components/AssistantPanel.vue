<script setup>
/**
 * 调解员的助手。
 *
 * ⚠️ 它**不写方案、不预测当事人反应、不判断谁对谁错**。
 * 这三条写在 ai/app/assistant.py 的提示词里，代码那边还有两道兜底：
 * 条号只能从检索结果里挑，预测性措辞会被扫出来报警。
 *
 * ⚠️ `sources` 是**代码查出来的法条原文**，不是模型复述的。
 * 界面上凡是显示条文的，一律从这儿取 —— 模型自己说的条号不可信。
 */
import { computed, nextTick, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { api } from '../api'
import { lawShort } from '../constants'
import CaseForm from './CaseForm.vue'

const props = defineProps({
  /** 可空 —— 主页那个助手没有案子，只答通用问题（2026-11-22） */
  caseId: { type: String, default: null },
  /** 当前会话。**由外面管**，这样同一个案子里关掉再打开还是同一场（2026-11-24） */
  sessionId: { type: String, default: '' },
  /** 调解员当前看的那场预演；可空（案子列表/主页的助手） */
  negId: { type: String, default: '' },
})
const open = defineModel({ type: Boolean, default: false })
// 助手抽屉里也放两个入口（2026-11-22）：原来它们挤在方案面板的标题行里，
// 用户的原话是「太不显眼」。放这儿，和「讲清提示」是同一件事。
const emit = defineEmits(['open-check', 'open-law', 'open-cases', 'update:sessionId',
  'case-created'])

const messages = ref([])
const draft = ref('')
const busy = ref(false)
const error = ref('')
/** 正在生成的那句话（增量拼起来） */
const live = ref('')
const scroller = ref(null)

/** 开场示例。**短一点、具体一点** —— 用户说原来那版「有点丑」，
 *  三条都长得像考试题。改成一句一个人会真的问出口的话。 */
const SUGGESTIONS = [
  { q: '体检标的四类问题有什么区别？', t: '四类问题' },
  { q: '现在谈不下去了，下一步该做什么？', t: '卡住了怎么办' },
  { q: '方案里这条为什么会被打回？', t: '解释某个提示' },
]
/** 没有案子时用这组 —— 主页那个助手答的是通用问题（2026-11-24） */
const SUGGESTIONS_GENERIC = [
  { q: '这个软件是干什么的？', t: '它是什么' },
  { q: '调解协议自己能申请强制执行吗？', t: '能不能执行' },
  { q: '我手上有个纠纷，能直接建案子吗？', t: '建案子' },
]
const sugs = computed(() => (props.caseId ? SUGGESTIONS : SUGGESTIONS_GENERIC))

/**
 * 会话交给外面管（2026-11-24 用户反馈两次）：
 *   · 在同一个案子里反复开关助手 = **同一场会话**，不该每次重开
 *   · 退出案子回到列表再进来 = 新会话（工作台那边会清掉 id）
 *   · **只点开不说话不算会话** —— 所以会话是「发第一句时才建」，不是打开就建
 *
 * 原来一打开就建会话，结果什么都没问也在历史里留了一条空记录。
 */
const sessionsOpen = ref(false)
// ── 从对话建案子（2026-11-24）─────────────────────────────────────
const draftMode = ref(false)
const draftOpen = ref(false)
const draftForm = ref(null)
const draftSaving = ref(false)

function startDraft() {
  draftMode.value = true
  draft.value = ''
}

/** 确认建案：走的是普通的新建案子接口，Java 是唯一写者 */
async function createFromDraft() {
  if (!draftForm.value) return
  if (!draftForm.value.title?.trim()) return ElMessage.warning('案子得有个名字')
  draftSaving.value = true
  try {
    const res = await api.createCase({
      title: draftForm.value.title.trim(),
      summary: (draftForm.value.summary || '').trim(),
      parties: draftForm.value.parties,
    })
    draftOpen.value = false
    draftMode.value = false
    ElMessage.success('案子建好了')
    emit('case-created', res.case_id)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    draftSaving.value = false
  }
}
const sessionList = ref([])
/** 正在看的是不是历史会话 —— 只影响提示文案，不影响能不能接着问 */
const viewingOld = ref(false)

watch(open, async (v) => {
  if (!v) return
  error.value = ''
  // 有会话就把那场的消息读出来；没有就先空着，等用户真的问了再建
  if (props.sessionId) {
    try {
      const res = await api.assistantMessages(props.sessionId)
      messages.value = res.messages || []
    } catch (e) {
      error.value = e.message
    }
  } else {
    messages.value = []
  }
  viewingOld.value = false
  await scrollDown()
})

/** 新开一场：把外面的会话 id 清空，下一条消息会建一个新的 */
function newSession() {
  emit('update:sessionId', '')
  messages.value = []
  viewingOld.value = false
}

async function openSessions() {
  try {
    const res = await api.assistantSessions()
    sessionList.value = res.sessions || []
    sessionsOpen.value = true
  } catch (e) {
    error.value = e.message
  }
}

async function useSession(s) {
  try {
    const res = await api.assistantMessages(s.session_id)
    emit('update:sessionId', s.session_id)
    messages.value = res.messages || []
    viewingOld.value = true
    sessionsOpen.value = false
    await scrollDown()
  } catch (e) {
    error.value = e.message
  }
}

/** 删掉一场历史会话。删的正好是当前这场，就顺手清空 */
async function removeSession(s) {
  try {
    await api.deleteAssistantSession(s.session_id)
    sessionList.value = sessionList.value.filter((x) => x.session_id !== s.session_id)
    if (props.sessionId === s.session_id) newSession()
  } catch (e) {
    error.value = e.message
  }
}

/** 会话列表上的时间 + 案子标签 */
function when(s) {
  const d = new Date(s.last_at || s.started_at)
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`
}

async function scrollDown() {
  await nextTick()
  scroller.value?.scrollTo?.({ top: scroller.value.scrollHeight })
}

async function send(text) {
  const q = (text ?? draft.value).trim()
  if (!q || busy.value) return
  draft.value = ''
  error.value = ''
  busy.value = true
  live.value = ''
  // 先显示出来 —— 用户要看见自己问的这句话进去了
  messages.value.push({ role: 'user', content: q, sources: [], warnings: [] })
  await scrollDown()
  try {
    // 第一次提问才建会话 —— 打开不建，空会话不进历史。
    // ⚠️ 用局部变量而不是等 props 更新：emit 之后父组件要下一次渲染才传回来，
    //    这中间直接读 props.sessionId 还是空的（上一版就是这么踩的）
    let sid = props.sessionId
    if (!sid) {
      const s = await api.startAssistantSession(props.caseId || null)
      sid = s.session_id
      emit('update:sessionId', sid)
    }
    if (draftMode.value) {
      const res = await api.caseDraft(sid, q)
      for (const m of res.messages || []) messages.value.push(m)
      if (res.ready) {
        draftForm.value = {
          title: res.draft?.title || '',
          summary: res.draft?.summary || '',
          parties: (res.draft?.parties || []).map((p) => ({
            role: p.role, name: p.name, position: p.position || '',
            bottom_line: '', life_situation: [], notes: '',
          })),
        }
        draftOpen.value = true
      }
      live.value = ''
      await scrollDown()
      return
    }
    const final = await api.askAssistant(sid, q, (t) => {
      live.value += t
      scrollDown()
    }, props.negId)
    live.value = ''
    messages.value.push(final)
  } catch (e) {
    error.value = e.message
    // 把没答成的那句话标出来，别让它看起来像助手没理人
    if (!messages.value.length || messages.value[messages.value.length - 1].role !== 'assistant') {
      messages.value.push({
        role: 'assistant',
        content: '（这一问没答上来：' + e.message + '）',
        sources: [],
        warnings: [],
        failed: true,
      })
    }
  } finally {
    busy.value = false
    await scrollDown()
  }
}
</script>

<template>
  <el-drawer v-model="open" title="解铃助手" size="440px" :close-on-click-modal="true">
    <div class="wrap">
      <!-- 两个按钮就够（2026-11-24 用户要求）：日历看历史、加号开新会话 -->
      <div class="sess-bar">
        <span class="sess-t">{{ viewingOld ? '历史会话' : '' }}</span>
        <el-button size="small" text title="历史会话" @click="openSessions">历史</el-button>
        <el-button size="small" text title="新开一场" @click="newSession">＋</el-button>
      </div>
      <div ref="scroller" class="msgs">
        <div v-if="!messages.length && !live" class="empty">
          <div class="empty-hd">可以问它</div>
          <div class="empty-sub">
            讲清某个提示是什么意思、卡住了给个方向、某个法条怎么说的。
          </div>
          <div class="sugs">
            <div v-for="s in sugs" :key="s.q" class="sug" @click="send(s.q)">
              <span class="sug-t">{{ s.t }}</span>
              <span class="sug-q">{{ s.q }}</span>
            </div>
          </div>
          <div class="empty-foot">
            它不写方案、不猜当事人会怎么反应、也不判断谁对谁错 —— 那些是预演和你的工作。
          </div>
        </div>

        <template v-for="(m, i) in messages" :key="i">
          <div class="msg" :class="m.role === 'user' ? 'me' : 'it'">
            <div class="who">{{ m.role === 'user' ? '你' : '助手' }}</div>
            <div class="bubble" :class="{ failed: m.failed }">{{ m.content }}</div>

            <!-- 依据：代码查出来的原文，不是模型复述的 -->
            <div v-if="m.sources?.length" class="src">
              <div class="src-hd">依据（原文照录）</div>
              <div v-for="s in m.sources" :key="s.article_no" class="src-item">
                <b>《{{ lawShort(s.law) }}》{{ s.article_label }}</b>
                <div class="src-text">{{ s.text }}</div>
              </div>
            </div>

            <div v-for="(w, j) in (m.warnings || [])" :key="'w' + j" class="warn">
              ⚠️ {{ w }}
            </div>
          </div>
        </template>

        <!-- 正在说 -->
        <div v-if="live" class="msg it">
          <div class="who">助手<span class="typing">正在想…</span></div>
          <div class="bubble live">{{ live }}<span class="caret" /></div>
        </div>

        <div v-if="busy && !live" class="msg it">
          <div class="who">助手<span class="typing">正在想…</span></div>
          <div class="bubble live"><span class="dots" /></div>
        </div>
      </div>

      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon
                style="margin: 8px 0" />

      <!-- 体检 / 查法条 / 查类案 放在输入框上面（2026-11-22 用户要求）：
           原来挂在抽屉顶上，跟输入区隔着一整屏对话，用的时候要往上找 -->
      <div class="tools">
        <el-button size="small" @click="emit('open-check')">方案体检</el-button>
        <el-button size="small" @click="emit('open-law')">查法条</el-button>
        <el-button size="small" @click="emit('open-cases')">查类案</el-button>
        <el-button size="small" type="primary" plain @click="startDraft">从对话建案子</el-button>
      </div>

      <div v-if="draftMode" class="draft-bar">
        <span>用大白话说说是什么事、双方分别是谁、现在卡在哪。信息不够我会问。</span>
        <el-button text size="small" @click="draftMode = false">取消</el-button>
      </div>

      <div class="input">
        <el-input
          v-model="draft" type="textarea" :rows="2" resize="none"
          placeholder="问点什么…（Enter 发送，Shift+Enter 换行）"
          @keydown.enter.exact.prevent="send()"
        />
        <el-button type="primary" :loading="busy" :disabled="!draft.trim()" @click="send()">
          发
        </el-button>
      </div>
    </div>
    <el-dialog v-model="draftOpen" title="确认一下，没问题就建案" width="660px"
               append-to-body :close-on-click-modal="false">
      <CaseForm v-if="draftForm" v-model="draftForm" />
      <div class="hint" style="margin-top: 8px">
        底线故意留空 —— 那是你自己对当事人的判断，助手不替你想。
      </div>
      <template #footer>
        <el-button @click="draftOpen = false">再改改</el-button>
        <el-button type="primary" :loading="draftSaving" @click="createFromDraft">建这个案子</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="sessionsOpen" title="历史会话" width="460px" append-to-body>
      <div v-if="!sessionList.length" class="hint">还没有历史会话。</div>
      <div v-for="s in sessionList" :key="s.session_id" class="sess-item"
           :class="{ on: s.session_id === props.sessionId }" @click="useSession(s)">
        <div class="sess-main">
          <div class="sess-when">{{ when(s) }}</div>
          <div class="sess-case">{{ s.case_title || '（没有案子）' }}</div>
        </div>
        <el-button text size="small" class="sess-del" @click.stop="removeSession(s)">删除</el-button>
      </div>
    </el-dialog>
  </el-drawer>
</template>

<style scoped>
.sess-bar {
  display: flex; align-items: center; gap: 4px;
  padding-bottom: 8px; border-bottom: 1px dashed var(--border); margin-bottom: 8px;
}
.sess-t { font-size: 12px; color: var(--text-2); margin-right: auto; }
.sess-item {
  display: flex; align-items: center; gap: 8px;
  border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 10px; margin-bottom: 6px; cursor: pointer;
}
.sess-main { flex: 1; }
.sess-del { flex: 0 0 auto; }
.sess-item:hover, .sess-item.on { border-color: var(--accent); }
.sess-when { font-size: 13px; }
.sess-case { font-size: 12px; color: var(--text-2); margin-top: 2px; }

.draft-bar {
  display: flex; align-items: center; gap: 8px;
  background: var(--accent-soft); border-radius: 8px;
  padding: 8px 10px; margin-bottom: 8px;
  font-size: 12px; line-height: 1.6; color: var(--text);
}
.draft-bar span { flex: 1; }

.tools {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 0 10px; border-top: 1px dashed var(--border);
}
.wrap { display: flex; flex-direction: column; height: 100%; }
.msgs { flex: 1; overflow-y: auto; padding-right: 4px; }

.empty { padding: 18px 4px; }
.empty-hd { font-weight: 600; margin-bottom: 6px; }
.empty-sub { font-size: 13px; color: var(--text-2); line-height: 1.7; }
.sugs { margin: 12px 0; display: flex; flex-direction: column; gap: 8px; }
.sug {
  display: flex; align-items: baseline; gap: 8px;
  border: 1px solid var(--border); border-radius: 10px; padding: 9px 12px;
  font-size: 13px; cursor: pointer; background: var(--panel);
  transition: border-color .15s, box-shadow .15s;
}
.sug:hover { border-color: var(--accent); box-shadow: 0 2px 8px rgba(0, 0, 0, .06); }
.sug-t { flex: 0 0 auto; font-weight: 600; color: var(--accent-fg); }
.sug-q { color: var(--text-2); font-size: 12px; }
.empty-foot {
  margin-top: 14px; padding-top: 10px; border-top: 1px dashed var(--border);
  font-size: 12px; color: var(--text-2); line-height: 1.7;
}

.msg { margin-bottom: 14px; }
.msg.me { text-align: right; }
.who { font-size: 11px; color: var(--text-2); margin-bottom: 4px; }
.bubble {
  display: inline-block; text-align: left; max-width: 95%;
  padding: 9px 12px; border-radius: 10px; font-size: 13.5px; line-height: 1.78;
  white-space: pre-wrap; word-break: break-word;
}
.me .bubble { background: var(--accent-soft); }
.it .bubble { background: var(--panel); border: 1px solid var(--border); }
.bubble.failed { border-color: var(--warn-line); color: var(--warn-fg); }
.bubble.live { border-style: dashed; }

.caret {
  display: inline-block; width: 2px; height: 1em; margin-left: 2px;
  background: var(--accent); vertical-align: -2px;
  animation: blink 1s steps(2, start) infinite;
}
@keyframes blink { to { visibility: hidden; } }
.dots::after { content: '···'; letter-spacing: 2px; color: var(--text-2); }
.typing { margin-left: 6px; color: var(--text-2); }

.src { margin-top: 8px; border-left: 3px solid var(--accent-line); padding-left: 10px; }
.src-hd { font-size: 11px; color: var(--text-2); margin-bottom: 4px; }
.src-item { font-size: 12.5px; line-height: 1.7; margin-bottom: 6px; }
.src-text { color: var(--text-2); white-space: pre-wrap; }

.warn {
  margin-top: 8px; font-size: 12px; color: var(--warn-fg);
  background: var(--warn-soft); border: 1px solid var(--warn-line);
  border-radius: 6px; padding: 6px 8px;
}

.input { display: flex; gap: 8px; align-items: flex-end; margin-top: 10px; }
</style>
