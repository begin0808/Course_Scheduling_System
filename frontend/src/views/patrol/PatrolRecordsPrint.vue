<script setup lang="ts">
// 列印巡堂紀錄(v1.9.22):手機存下來的紀錄,同一天同一節放在一起
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import type { ApiError } from '@/api/client'
import { listPatrolRecords } from '@/api/patrol'
import type { PatrolRecord } from '@/api/patrol'
import { shortDate } from '@/views/substitution/logText'
import { groupRecords } from './patrolText'

const route = useRoute()
const [from, to, q] = [route.query.from, route.query.to, route.query.q].map((x) => String(x ?? ''))
const title = ref('')
const records = ref<PatrolRecord[]>([])
const truncated = ref(false)
const error = ref('')
const loading = ref(true)
const groups = computed(() => groupRecords(records.value))

function doPrint() {
  window.print()
}
function doClose() {
  window.close()
}
onMounted(async () => {
  try {
    const r = await listPatrolRecords(Number(route.query.semester_id), from, to, q)
    title.value = r.title
    records.value = r.records
    truncated.value = r.truncated
    if (!r.records.length) error.value = '這段期間沒有巡堂紀錄'
  } catch (e) {
    error.value = (e as ApiError).message || '無法列印巡堂紀錄'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="sheet">
    <div class="no-print toolbar">
      <span v-if="truncated">筆數太多,只列出最近的 {{ records.length }} 筆</span>
      <button type="button" data-testid="rp-print" @click="doPrint">列印</button>
      <button type="button" @click="doClose">關閉</button>
    </div>
    <p v-if="loading" class="msg">載入中…</p>
    <p v-else-if="error" class="msg" data-testid="rp-error">{{ error }}</p>
    <section v-else class="page" data-testid="rp-page">
      <h1>{{ title }}巡堂紀錄</h1>
      <p class="meta">
        {{ shortDate(from) }}<template v-if="to !== from"> 到 {{ shortDate(to) }}</template>,共 {{ records.length }} 筆<template v-if="q">(搜尋:{{ q }})</template>
      </p>
      <table>
        <colgroup>
          <col style="width: 10%"><col style="width: 13%"><col style="width: 13%"><col style="width: 11%">
          <col style="width: 15%"><col style="width: 15%"><col><col style="width: 11%">
        </colgroup>
        <thead>
          <tr>
            <th>班級</th><th>科目</th><th>教師</th><th>教室</th><th>授課情形</th><th>學生學習</th><th>備註</th><th>巡堂人員</th>
          </tr>
        </thead>
        <tbody v-for="g in groups" :key="`${g.date}${g.period_name}`">
          <tr class="group"><td colspan="8">{{ shortDate(g.date) }} {{ g.period_name }}</td></tr>
          <tr v-for="r in g.rows" :key="r.id" data-testid="rp-row">
            <td>{{ r.target_name }}</td><td>{{ r.subject }}</td><td>{{ r.teacher }}</td><td>{{ r.room }}</td>
            <td>{{ r.teaching.join('、') }}</td><td>{{ r.learning.join('、') }}</td>
            <td class="left">{{ [r.note, r.remark].filter(Boolean).join(';') }}</td><td>{{ r.patroller_name }}</td>
          </tr>
        </tbody>
      </table>
      <div class="foot"><div class="sign">巡堂簽名:______________　教務主任:______________</div></div>
    </section>
  </div>
</template>

<style scoped src="./patrolPrint.css"></style>
