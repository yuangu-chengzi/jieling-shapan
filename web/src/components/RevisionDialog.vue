<script setup>
/**
 * 「看完预演，把方案往某个方向调一次」的结果。
 *
 * ⚠️ 新版本**已经在服务端存好了**（不存的话血缘就断了，见 docs/方案迭代设计.md §五·3）。
 *    所以这里只有「知道了」，没有「保存」。
 *
 * ⚠️ 逐条改动是 Python 那边用代码 diff 出来的，不是模型自述的 ——
 *    模型说「我把金额提高了」不算数，正文对不上就是没改。
 */
const props = defineProps({
  revision: { type: Object, default: null },
})
const open = defineModel({ type: Boolean, default: false })

const KIND_CLS = { 改: 'k-mod', 新增: 'k-add', 删除: 'k-del' }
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

      <div class="tip">
        左边已经切到 v{{ revision.plan?.version }}。要用这版<b>再跑一场</b>预演，
        到上面点「重来」。
      </div>
    </template>

    <template #footer>
      <el-button type="primary" @click="open = false">知道了</el-button>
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
  padding: 10px 12px; margin-bottom: 8px; background: #fafbfc;
}
.k {
  font-size: 11px; padding: 0 7px; border-radius: 4px; margin-right: 8px;
}
.k-mod { background: var(--warn-soft); color: var(--warn); }
.k-add { background: var(--ok-soft); color: var(--ok); }
.k-del { background: var(--bad-soft); color: var(--bad); }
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
.f-a { background: var(--accent-soft); color: var(--accent); }
.f-b { background: var(--ok-soft); color: var(--ok); }
.f-n { background: var(--bg); color: var(--text-3); }

.tip {
  margin-top: 16px; padding: 10px 12px; border-radius: 8px;
  background: var(--accent-soft); font-size: 13px; line-height: 1.7;
}
</style>
