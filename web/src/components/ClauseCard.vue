<script setup>
import { computed } from 'vue'

const props = defineProps({
  clause: { type: Object, required: true },
  reactionA: { type: Object, default: null },
  reactionB: { type: Object, default: null },
  nameA: { type: String, default: '甲方' },
  nameB: { type: String, default: '乙方' },
  editable: { type: Boolean, default: false },
})
const emit = defineEmits(['update:text', 'remove'])

// 枚举值直接来自后端，前端不维护映射表（见 API契约）
const CLS = {
  接受: 'v-ok',
  有条件接受: 'v-warn',
  拒绝: 'v-bad',
}

function cls(r) {
  return CLS[r?.verdict] || 'v-warn'
}
</script>

<template>
  <div class="clause">
    <div class="clause-hd">
      <div class="clause-no">{{ clause.clause_id }}</div>
      <div class="clause-text">
        <el-input
          v-if="editable"
          :model-value="clause.text"
          type="textarea"
          :autosize="{ minRows: 1, maxRows: 4 }"
          @update:model-value="emit('update:text', $event)"
        />
        <span v-else>{{ clause.text }}</span>
      </div>
      <el-button
        v-if="editable"
        link
        type="danger"
        size="small"
        @click="emit('remove')"
      >删</el-button>
    </div>

    <div v-if="reactionA || reactionB" class="clause-bd">
      <div v-for="(r, i) in [reactionA, reactionB]" :key="i">
        <div style="display: flex; align-items: center; gap: 8px; margin-bottom: 4px">
          <span style="font-size: 12px; color: var(--text-3)">
            {{ i === 0 ? nameA : nameB }}
          </span>
          <span v-if="r" class="verdict" :class="cls(r)">{{ r.verdict }}</span>
        </div>
        <template v-if="r">
          <div class="reason">{{ r.reason }}</div>
          <div v-if="r.what_would_change && r.what_would_change.length > 2" class="cond">
            <b>什么条件下会接受：</b>{{ r.what_would_change }}
          </div>
        </template>
        <div v-else class="hint">（没有反应）</div>
      </div>
    </div>
  </div>
</template>
