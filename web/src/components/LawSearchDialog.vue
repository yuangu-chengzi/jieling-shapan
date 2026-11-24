<script setup>
/**
 * 查法条 / 类案。
 *
 * ⚠️ **不调模型**，纯 BM25，毫秒级 —— 调解员当着当事人的面查，等不了八秒。
 *
 * ⚠️ 界面上每一句「依据」都是**原文切片**，由后端过了一道逐字校验
 * （`ai/app/rag/cite.py`）才返回来。`verified=false` 的不会显示引文。
 * 一条编造的法条比没有法条更糟 —— 因为它看起来很可信。
 *
 * ⚠️ 诚实标注：**问得具体才准**。整段案情一把梭下去召回并不好
 * （回测数字见 docs/法条检索.md），所以这里默认从「当前方案里选中的条款」
 * 或调解员自己打的几个关键词出发。
 */
import { computed, ref, watch } from 'vue'
import { api } from '../api'
import { lawShort } from '../constants'

const props = defineProps({
  caseId: { type: String, required: true },
  clauses: { type: Array, default: () => [] },
  /** 从「查法条」还是「查类案」进来的。界面分成两个入口，弹窗共用（2026-11-22） */
  initialTab: { type: String, default: 'statutes' },
})
const open = defineModel({ type: Boolean, default: false })

const query = ref('')
const loading = ref(false)
const error = ref('')
const statutes = ref([])
const cases = ref([])
const searched = ref(false)
/** 判决结果是**答案**。给调解员看没问题，但打开前让人知道这是什么。 */
const showOutcome = ref(false)
/** 哪些法条的正文展开了。默认全收着 —— 先给「这条为什么跟你有关」。 */
const opened = ref({})
/** 法条 / 类案 分成两栏（2026-11-22）：混在一页里，往下滚是两类东西，读着乱 */
const tab = ref('statutes')
const toggleText = (k) => { opened.value = { ...opened.value, [k]: !opened.value[k] } }

/**
 * 标签 → 人话。用来说明「这一条管的是哪一类事」。
 *
 * ⚠️ 这是**规则拼出来的**，不是模型写的 —— 检索不调模型，解释也不调。
 * 拼错的代价是误导，所以只用后端确实返回的字段（issue_tags + chapter）。
 */
const TAG_TEXT = {
  structure: '结构改动（拆、搭、改）',
  money: '钱怎么算（赔偿、费用分摊）',
  relocation: '挪位置（外机、管道、门）',
  daylight: '采光遮挡',
  process: '程序（该找谁、怎么走）',
  other: '相邻关系的一般规则',
}
const tagText = (s) => (s.issue_tags || []).map((t) => TAG_TEXT[t]).filter(Boolean).join('、')
/** 「第一编 总则 / 第八章 民事责任」→ 只要最后一节 */
const chapterTail = (c) => (c || '').split('/').pop().trim()

/** 开场默认拿方案第一条当查询 —— 空白框对着人，没人知道该查什么 */
watch(open, (v) => {
  if (!v) return
  error.value = ''
  tab.value = props.initialTab === 'cases' ? 'cases' : 'statutes'
  if (!query.value) query.value = (props.clauses[0]?.text || '').slice(0, 60)
  if (query.value.trim()) run()
})

/** 方案里的条款，点一下就拿来查 */
const clauseChips = computed(() =>
  props.clauses
    .map((c, i) => ({ id: c.clause_id ?? i, text: (c.text || '').trim() }))
    .filter((c) => c.text))

function useClause(text) {
  // 条款常常很长，取前 60 字当查询 —— 太长反而把 BM25 稀释掉
  query.value = text.slice(0, 60)
  run()
}

async function run() {
  const q = query.value.trim()
  if (!q) return
  loading.value = true
  error.value = ''
  searched.value = false
  opened.value = {}
  try {
    const res = await api.lawSearch(props.caseId, q, 5, showOutcome.value)
    statutes.value = res.statutes || []
    cases.value = res.cases || []
    searched.value = true
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

async function toggleOutcome() {
  showOutcome.value = !showOutcome.value
  if (searched.value) await run()
}
</script>

<template>
  <el-dialog v-model="open" title="查法条 · 类案" width="780px">
    <div class="bar">
      <el-input v-model="query" placeholder="用你自己的话说，比如「楼上空调外机滴水把墙泡了」"
                clearable @keyup.enter="run" />
      <el-button type="primary" :loading="loading" @click="run">查</el-button>
    </div>

    <div v-if="clauseChips.length" class="chips">
      <span class="chips-hd">拿方案里的条款去查：</span>
      <!-- ⚠️ 只写「第 3 条」的话，调解员对不上是哪一条（2026-11-22 反馈：
           「这一条方案根本没显示全」）。带上开头几个字，长的一律省略号 + 悬停看全文。 -->
      <el-tag v-for="c in clauseChips" :key="c.id" class="chip"
              :title="c.text" @click="useClause(c.text)">
        第 {{ c.id }} 条 · {{ c.text.length > 10 ? c.text.slice(0, 10) + '…' : c.text }}
      </el-tag>
    </div>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon />

    <div v-if="loading" class="hint">正在查…</div>

    <template v-if="searched && !loading">
      <el-tabs v-model="tab" class="tabs">
      <el-tab-pane :label="`法条（${statutes.length}）`" name="statutes">
      <div class="sec-hd">引文是原文切片，已逐字校验</div>
      <div v-if="!statutes.length" class="hint">
        没找到相关法条。换个说法试试 —— 用「漏水、采光、搭建、噪声」这类词比用「太过分了」管用。
      </div>
      <div v-for="s in statutes" :key="s.article_no" class="card">
        <div class="card-hd">
          <b>《{{ lawShort(s.law) }}》{{ s.article_label }}</b>
          <span v-if="chapterTail(s.chapter)" class="sub">{{ chapterTail(s.chapter) }}</span>
          <button class="more" @click="toggleText(s.article_no)">
            {{ opened[s.article_no] ? '收起全文' : '看原文' }}
          </button>
        </div>
        <!-- ⭐ 先说「为什么给你看这条」，再给正文（2026-11-22 用户要求：
             一打开就是一屏法条，不知道它为什么出现）。 -->
        <div v-if="tagText(s)" class="why">这一条管的是<b>{{ tagText(s) }}</b></div>
        <div v-if="opened[s.article_no]" class="text">{{ s.text }}</div>
        <div v-if="!s.verified" class="warn">⚠️ 这条引文没通过逐字校验，已隐去</div>
      </div>

      </el-tab-pane>
      <el-tab-pane :label="`类案（${cases.length}）`" name="cases">
      <div class="sec-hd">
        从真实判决里找的
        <el-button size="small" text @click="toggleOutcome">
          {{ showOutcome ? '隐藏判决结果' : '显示判决结果' }}
        </el-button>
      </div>
      <div v-if="!cases.length" class="hint">没有相近的案子。</div>
      <div v-for="c in cases" :key="c.case_no" class="card">
        <div class="card-hd">
          <b>{{ c.case_no }}</b>
          <span class="sub">{{ c.court }}</span>
        </div>
        <div class="row"><span class="lab">诉</span>{{ c.claim }}</div>
        <div class="row"><span class="lab">辩</span>{{ c.defense }}</div>
        <template v-if="showOutcome && c.outcome">
          <div class="row out"><span class="lab">判</span>{{ c.outcome }}</div>
        </template>
      </div>

      </el-tab-pane>
      </el-tabs>
      <div class="foot">
        问得具体才准。「整段案情」直接丢进来召回并不好 —— 这是实测出来的，
        不是谦虚。所以上面给了「拿方案里的条款去查」这一排。
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.bar { display: flex; gap: 8px; margin-bottom: 10px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 12px; }
.chips-hd { font-size: 12px; color: var(--muted, #888); }
.chip { cursor: pointer; }
.sec-hd { font-size: 13px; font-weight: 600; margin-bottom: 8px; }
.sec-hd .sub { font-weight: 400; color: var(--muted, #888); font-size: 12px; margin-left: 6px; }
.card { border: 1px solid var(--line, #eee); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; }
.card-hd { display: flex; gap: 10px; align-items: baseline; margin-bottom: 6px; }
.card-hd .sub { font-size: 12px; color: var(--muted, #888); }
.text { font-size: 13px; line-height: 1.7; white-space: pre-wrap; overflow-wrap: anywhere; }
.why { font-size: 12px; color: var(--muted, #888); margin-bottom: 6px; }
.why b { color: var(--text-2, #555); font-weight: 600; }
.more {
  margin-left: auto; flex: 0 0 auto;
  border: 1px solid var(--line, #eee); border-radius: 6px; background: #fff;
  color: var(--text-2, #555); font-size: 12px; padding: 2px 8px; cursor: pointer;
}
.more:hover { background: var(--accent-soft, #eef); }
.row { font-size: 13px; line-height: 1.7; margin-top: 4px; overflow-wrap: anywhere; }
.lab { display: inline-block; width: 18px; color: var(--muted, #888); }
.out { color: var(--accent, #2c6); }
.warn { font-size: 12px; color: var(--warn, #c80); margin-top: 6px; }
.hint { font-size: 13px; color: var(--muted, #888); }
.foot { margin-top: 16px; padding-top: 10px; border-top: 1px dashed var(--line, #eee);
        font-size: 12px; color: var(--muted, #888); line-height: 1.7; }
</style>
