<script setup>
// 新建案子和编辑案子共用这一个表单。
// ⚠️ 别在两边各写一套 —— 字段一多就必然对不上。
const model = defineModel({ type: Object, required: true })

// 生活状况会并进人设喂给模型 —— 夜班、老人同住、孩子备考，
// 这些直接决定当事人能让到哪一步。也可以自己填。
const LIFE_OPTIONS = [
  '上班族', '倒班/夜班', '退休', '全职在家', '独居', '与老人同住',
  '有学龄孩子', '经济困难', '长期患病', '做小生意', '租客', '房东',
]

defineProps({
  allowRemoveParty: { type: Boolean, default: false },
})

function addParty() {
  const n = model.value.parties.length + 1
  model.value.parties.push({
    role: n === 1 ? '甲方' : n === 2 ? '乙方' : `第${n}方`,
    name: '', position: '', bottom_line: '', life_situation: [], notes: '',
  })
}
function removeParty(i) {
  model.value.parties.splice(i, 1)
}
</script>

<template>
  <el-form label-width="76px" label-position="right">
    <el-form-item label="案子名">
      <el-input v-model="model.title" placeholder="比如：楼上漏水赔偿" maxlength="40" />
    </el-form-item>
    <el-form-item label="案情">
      <el-input
        v-model="model.summary"
        type="textarea"
        :autosize="{ minRows: 3, maxRows: 8 }"
        placeholder="谁和谁、因为什么、现在到什么程度了"
      />
    </el-form-item>

    <div class="hint" style="margin: 6px 0 10px">
      「底线」是你自己的判断，**不会给对方 agent 看到**，
      但它是预演准不准的关键，别空着。
    </div>

    <div v-for="(p, i) in model.parties" :key="i" class="party-form">
      <div class="party-form-hd">
        第 {{ i + 1 }} 方
        <el-button
          v-if="allowRemoveParty && model.parties.length > 2"
          link type="danger" size="small" style="float: right"
          @click="removeParty(i)"
        >移除</el-button>
      </div>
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
          multiple filterable allow-create default-first-option
          :reserve-keyword="false"
          placeholder="可选；也可以自己打。这些会并进人设"
          style="width: 100%"
        >
          <el-option v-for="o in LIFE_OPTIONS" :key="o" :label="o" :value="o" />
        </el-select>
      </el-form-item>
      <el-form-item label="备注">
        <el-input v-model="p.notes" placeholder="性格、顾虑、两家过往的恩怨（可选）" />
      </el-form-item>
    </div>

    <el-button v-if="allowRemoveParty && model.parties.length < 4" link type="primary" @click="addParty">
      + 再加一方
    </el-button>
  </el-form>
</template>

<style scoped>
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
  overflow: hidden;
}
</style>
