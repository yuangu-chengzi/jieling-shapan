<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { api } from '../api'

const props = defineProps({
  caseId: { type: String, required: true },
  parties: { type: Array, default: () => [] },
})
const visible = defineModel({ type: Boolean, default: false })

const form = reactive({ party: '', text: '' })
const loading = ref(false)
const error = ref('')
const result = ref(null)

// 打开时默认选第一方
watch(visible, (v) => {
  if (v) {
    form.party = form.party || props.parties[0]?.name || ''
    error.value = ''
  }
})

const negHint = {
  开价: '这是在开价 —— 数字可以谈，别急着还价',
  条件: '这是在提条件 —— 找他要的那个「如果」',
  红线: '这是红线 —— 别在这上面劝，绕过去找替代',
  情绪表达: '这是情绪 —— 先接住，别急着谈方案',
  已让步: '这是让步 —— 值得点出来，帮他确认自己的善意',
}

const issueTags = computed(() => result.value?.issues || [])
const findings = computed(() =>
  (result.value?.findings || []).filter((f) => f.severity !== 'low')
)

async function run() {
  if (!form.text.trim()) return (error.value = '先把当事人说的话粘进来')
  loading.value = true
  error.value = ''
  result.value = null
  try {
    result.value = await api.analyze(props.caseId, form.party, form.text.trim())
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <el-dialog v-model="visible" title="这句话什么意思" width="720px" :close-on-click-modal="false">
    <div class="hint" style="margin-bottom: 10px">
      把当事人说的一句话粘进来，看看他字面在要什么、这句话是什么性质，
      以及有没有一种相反的可能。<strong>它给的是假设，不是判断</strong>，别照读。
    </div>

    <el-form label-width="60px">
      <el-form-item label="谁说的">
        <el-select v-model="form.party" style="width: 200px">
          <el-option v-for="p in parties" :key="p.role" :label="`${p.role} · ${p.name}`" :value="p.name" />
        </el-select>
      </el-form-item>
      <el-form-item label="原话">
        <el-input
          v-model="form.text"
          type="textarea"
          :autosize="{ minRows: 3, maxRows: 8 }"
          placeholder="照他说的原样粘，别加工"
        />
      </el-form-item>
    </el-form>

    <el-button type="primary" :loading="loading" @click="run">看这句话</el-button>

    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon style="margin-top: 14px" />

    <div v-if="result" class="result">
      <div class="block">
        <div class="block-label">他字面上在要什么</div>
        <div class="block-main">{{ result.surface_demand?.literal_demand }}</div>
        <div class="block-quote">「{{ result.surface_demand?.evidence }}」</div>
      </div>

      <div v-if="issueTags.length" class="block">
        <div class="block-label">碰到了哪些争点</div>
        <div style="display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px">
          <el-tag
            v-for="(it, i) in issueTags" :key="i"
            size="small" effect="plain"
            :type="it.negotiability === '红线' ? 'danger' : it.negotiability === '已让步' ? 'success' : 'info'"
          >
            {{ it.label }} · {{ it.stance }} · {{ it.negotiability }}
          </el-tag>
        </div>
        <div v-if="negHint[issueTags[0]?.negotiability]" class="block-advice">
          {{ negHint[issueTags.find((x) => x.negotiability === '红线')?.negotiability || issueTags[0].negotiability] }}
        </div>
      </div>

      <div class="block">
        <div class="block-label">相反的可能</div>
        <div v-if="result.contrary" class="block-main">{{ result.contrary.hypothesis }}</div>
        <div v-else class="block-muted">红队没找到真正相反的可能 —— 这条不是漏了，是确实没有。</div>
        <div v-if="result.contrary?.if_true_changes" class="block-advice">
          如果成立，下一步会变成：{{ result.contrary.if_true_changes }}
        </div>
      </div>

      <div v-if="result.suggested_wording?.text" class="block">
        <div class="block-label">
          可以的话
          <el-tag size="small" :type="result.suggested_wording.suitability === '适合直接说' ? 'success' : 'warning'"
                  effect="plain" style="margin-left: 6px">
            {{ result.suggested_wording.suitability }}
          </el-tag>
        </div>
        <div class="block-main">{{ result.suggested_wording.text }}</div>
        <div class="block-muted">{{ result.suggested_wording.why }}</div>
      </div>

      <div v-if="findings.length" class="block">
        <div class="block-label">检查提示</div>
        <div v-for="(f, i) in findings" :key="i" class="block-warn">
          <el-tag size="small" :type="f.severity === 'high' ? 'danger' : 'warning'" effect="plain">
            {{ f.severity === 'high' ? '高' : '中' }}
          </el-tag>
          {{ f.message }}
        </div>
      </div>
    </div>

    <template #footer>
      <el-button @click="visible = false">关闭</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.result { margin-top: 16px; border-top: 1px solid var(--border); padding-top: 14px; }
.block { margin-bottom: 16px; }
.block-label {
  font-size: 12px; color: var(--text-3); margin-bottom: 6px;
  display: flex; align-items: center;
}
.block-main { font-size: 14px; line-height: 1.7; }
.block-quote { font-size: 12px; color: var(--text-2); margin-top: 4px; }
.block-advice {
  margin-top: 8px; padding: 8px 10px; background: var(--accent-soft);
  border: 1px solid var(--accent-line); border-radius: 6px;
  font-size: 13px; color: var(--accent-fg); line-height: 1.6;
}
.block-muted { font-size: 13px; color: var(--text-3); }
.block-warn { font-size: 13px; color: var(--text-2); margin-top: 6px; line-height: 1.6; }
</style>
