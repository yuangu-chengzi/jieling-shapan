<script setup>
import { computed } from 'vue'

const props = defineProps({
  judge: { type: Object, default: null },
  warnings: { type: Array, default: () => [] },
})

// 排序也由后端给了严重度，前端只按它排；不自己判断轻重
const SEV_ORDER = { deal_breaker: 0, negotiable: 1, minor: 2 }
const SEV_CLASS = { deal_breaker: 'sev-deal', negotiable: 'sev-neg', minor: 'sev-minor' }
const SEV_TEXT = { deal_breaker: '致命', negotiable: '可谈', minor: '细节' }

const points = computed(() =>
  [...(props.judge?.rejection_points || [])].sort(
    (a, b) => (SEV_ORDER[a.severity] ?? 9) - (SEV_ORDER[b.severity] ?? 9)
  )
)

const verdictClass = computed(() => {
  const v = props.judge?.overall
  if (v === '能成') return 'vb-ok'
  if (v === '谈不成') return 'vb-bad'
  return 'vb-warn'
})
</script>

<template>
  <div v-if="judge">
    <div class="verdict-box" :class="verdictClass">{{ judge.overall }}</div>
    <div class="next-move">
      <b>下一步：</b>{{ judge.next_move }}
    </div>

    <div v-if="judge.cross_note" class="next-move" style="margin-top: 8px">
      <b>条款之间的关联：</b>{{ judge.cross_note }}
    </div>

    <div v-if="points.length" style="margin-top: 16px">
      <div style="font-size: 12px; color: var(--text-3); margin-bottom: 8px">
        打回点 · {{ points.length }} 条
      </div>
      <div v-for="(p, i) in points" :key="i" class="reject">
        <div class="sev" :class="SEV_CLASS[p.severity] || 'sev-minor'" />
        <div class="reject-body">
          <div class="reject-point">
            第 {{ p.clause_id }} 条
            <span style="font-weight: 400; color: var(--text-3); font-size: 12px">
              · {{ SEV_TEXT[p.severity] || p.severity }} · {{ p.raised_by }}
            </span>
          </div>
          <div class="reason">{{ p.point }}</div>
          <div class="reject-fix"><b>怎么改：</b>{{ p.fix }}</div>
        </div>
      </div>
    </div>

    <div v-if="warnings.length" style="margin-top: 16px">
      <div style="font-size: 12px; color: var(--text-3); margin-bottom: 8px">检查提示</div>
      <div v-for="(w, i) in warnings" :key="i" class="next-move" style="margin-bottom: 8px">
        {{ w }}
      </div>
    </div>
  </div>

  <div v-else class="empty">
    <div style="font-size: 28px; opacity: 0.25">◎</div>
    <div>推演完成后，这里会显示结论和打回点</div>
  </div>
</template>
