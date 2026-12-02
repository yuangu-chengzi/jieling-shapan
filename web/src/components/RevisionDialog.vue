<script setup>
/**
 * 「看完推演，把方案往某个方向调一次」的结果。
 *
 * ⚠️ 新版本**已经在服务端存好了**（不存的话血缘就断了，见 docs/方案迭代设计.md §五·3）。
 *
 * ⚠️ 2026-11-24 改过：原来只有「知道了」，而且**弹窗还没关，下一场推演已经开跑了**
 *    （用户：「我还没点知道了第二轮对话已经开始跑了，还是连跑两轮」）。
 *    现在：新方案在这里**可以直接改**，点「用这版开始推演」才真的开下一场 ——
 *    改过的条款会作为新版本存下来（planId 传 null，让服务端自动编号）。
 *
 * ⚠️ 逐条改动是 Python 那边用代码 diff 出来的，不是模型自述的 ——
 *    模型说「我把金额提高了」不算数，正文对不上就是没改。
 */
import { computed, ref, watch } from 'vue'

const props = defineProps({
  revision: { type: Object, default: null },
})
const open = defineModel({ type: Boolean, default: false })
const emit = defineEmits(['confirm'])

const KIND_CLS = { 改: 'k-mod', 新增: 'k-add', 删除: 'k-del' }

/** 可编辑的新方案副本 */
const draft = ref([])
watch(() => props.revision, (r) => {
  draft.value = (r?.plan?.clauses || []).map((c) => ({ ...c }))
}, { immediate: true })

/** 有没有动过 —— 动过就不能沿用原来那版的 plan_id（不然改动不会存下来） */
const dirty = computed(() => {
  const a = (props.revision?.plan?.clauses || []).map((c) => (c.text || '').trim())
  const b = draft.value.map((c) => (c.text || '').trim())
  return a.length !== b.length || a.some((t, i) => t !== b[i])
})

function addClause() {
  const used = draft.value.map((c) => Number(c.clause_id)).filter((n) => !isNaN(n))
  draft.value.push({ clause_id: String((used.length ? Math.max(...used) : 0) + 1), text: '' })
}
function removeClause(i) { draft.value.splice(i, 1) }

function confirm() {
  emit('confirm', {
    clauses: draft.value.map((c) => ({ clause_id: String(c.clause_id), text: c.text })),
    planId: dirty.value ? null : (props.revision?.plan?.plan_id || null),
  })
  open.value = false
}
</script>

<template>
  <el-dialog v-model="open" title="方案已调整并存为新版本" width="760px">
    <template v-if="revision">
      <div class="hd">
        <span class="ver">v{{ revision.plan?.version }}</span>
        <span class="note">{{ revision.plan?.note }}</span>
      </div>

      <div class="sub">改了什么</div>
      <div v-if="!revision.changed?.length" class="hint">（没有任何改动）</div>
      <div v-for="c in revision.changed || []" :key="c.clause_id + c.kind" class="chg">
        <span class="k" :class="KIND_CLS[c.kind] || 'k-mod'">{{ c.kind }}</span>
        <span class="cid">第 {{ c.clause_id }} 条</span>
        <div v-if="c.before" class="old">{{ c.before }}</div>
        <div v-if="c.after" class="new">{{ c.after }}</div>
      </div>

      <div class="sub">为什么</div>
      <div class="why">{{ revision.why }}</div>

      <template v-if="revision.deltas?.length">
        <div class="sub">方向（谁占便宜）</div>
        <div class="deltas">
          <span v-for="(d, i) in revision.deltas" :key="i" class="delta"
                :class="d.favors === '甲方' ? 'f-a' : d.favors === '乙方' ? 'f-b' : 'f-n'">
            {{ d.target }} · {{ d.favors }}
          </span>
        </div>
      </template>

      <el-alert v-for="(w, i) in revision.warnings || []" :key="i" :title="w"
                type="warning" :closable="false" show-icon style="margin-top: 10px" />

      <!-- ⭐ 新方案在这里就能改（2026-11-24 用户要求：
           「不是只有知道了这个选项，而是能直接在给的方案原本上修改」） -->
      <div class="sub">新方案（可以直接改）</div>
      <div v-for="(c, i) in draft" :key="i" class="edit-row">
        <span class="cid">{{ c.clause_id }}</span>
        <el-input v-model="c.text" type="textarea" :autosize="{ minRows: 1, maxRows: 4 }" />
        <el-button text size="small" @click="removeClause(i)">删</el-button>
      </div>
      <el-button size="small" @click="addClause">+ 加一条</el-button>

      <div class="tip">
        改过的话会存成一个<b>新版本</b>；点下面的按钮直接开下一场推演（第一轮会自动跑）。
      </div>
    </template>

    <template #footer>
      <el-button @click="open = false">先不开</el-button>
      <el-button type="primary" @click="confirm">用这版开始推演</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.hd { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; }
.ver {
  font-weight: 600; color: #fff; background: var(--accent);
  padding: 1px 10px; border-radius: 5px; font-size: 13px;
}
.note { font-size: 13px; color: var(--text-2); }

.sub { font-size: 12px; color: var(--text-3); margin: 14px 0 6px; }

.chg {
  border: 1px solid var(--border); border-radius: 8px;
  padding: 10px 12px; margin-bottom: 8px; background: var(--surface);
}
.k {
  font-size: 11px; padding: 0 7px; border-radius: 4px; margin-right: 8px;
}
.k-mod { background: var(--warn-soft); color: var(--warn-fg); border: 1px solid var(--warn-line); }
.k-add { background: var(--ok-soft); color: var(--ok-fg); border: 1px solid var(--ok-line); }
.k-del { background: var(--bad-soft); color: var(--bad-fg); border: 1px solid var(--bad-line); }
.cid { font-size: 12px; color: var(--text-3); }
.old {
  margin-top: 6px; font-size: 13px; line-height: 1.7;
  color: var(--text-3); text-decoration: line-through;
}
.new { margin-top: 4px; font-size: 13px; line-height: 1.7; color: var(--text); }

.why {
  background: var(--bg); padding: 10px 12px; border-radius: 8px;
  font-size: 13px; line-height: 1.75; color: var(--text-2);
}

.deltas { display: flex; flex-wrap: wrap; gap: 6px; }
.delta { font-size: 12px; padding: 1px 9px; border-radius: 20px; }
.f-a { background: var(--accent-soft); color: var(--accent-fg); border: 1px solid var(--accent-line); }
.f-b { background: var(--ok-soft); color: var(--ok-fg); border: 1px solid var(--ok-line); }
.f-n { background: var(--bg); color: var(--text-3); border: 1px solid var(--border); }

.edit-row { display: flex; gap: 8px; align-items: flex-start; margin-bottom: 6px; }
.edit-row .cid { flex: 0 0 auto; width: 18px; color: var(--text-3); font-size: 12px; padding-top: 8px; }
.edit-row :deep(.el-textarea) { flex: 1; }

.tip {
  margin-top: 16px; padding: 10px 12px; border-radius: 8px;
  background: var(--accent-soft); font-size: 13px; line-height: 1.7;
}
</style>
