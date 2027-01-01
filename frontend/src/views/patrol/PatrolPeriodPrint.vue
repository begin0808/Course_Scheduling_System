<script setup lang="ts">
// 列印「這一節」(v1.9.22):整天的巡堂表班級多時要印好幾頁,只巡一節時改印這張,
// 一班一列的 A4 直式清單。內容是儀表板上那一節(已套用當天的調代課)。
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import type { ApiError } from '@/api/client'
import { getRound } from '@/api/patrol'
import type { Round } from '@/api/patrol'
import { shortDate } from '@/views/substitution/logText'
import { periodToShow } from './patrolText'

const route = useRoute()
const data = ref<Round | null>(null)
const error = ref('')
const loading = ref(true)

const pages = computed(() => (data.value?.sections ?? [])
  .filter((s) => s.current !== null)
  .map((s) => ({ table: s.table_name, period: periodToShow(s, undefined) })))
const legendLines = computed(() => (data.value?.legend ?? '').split('\n').filter((l) => l.trim()))

function doPrint() {
  window.print()
}
function doClose() {
  window.close()
}
onMounted(async () => {
  try {
    data.value = await getRound(
      Number(route.query.semester_id), { at: String(route.query.at ?? '') })
    if (data.value.message) error.value = data.value.message
    else if (!pages.value.length) error.value = '現在沒有在上課的節次'
  } catch (e) {
    error.value = (e as ApiError).message || '無法產生巡堂表'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="sheet">
    <div class="no-print toolbar">
      <button type="button" data-testid="pp-print" @click="doPrint">列印</button>
      <button type="button" @click="doClose">關閉</button>
    </div>
    <p v-if="loading" class="msg">載入中…</p>
    <p v-else-if="error" class="msg" data-testid="pp-error">{{ error }}</p>
    <section v-for="p in error ? [] : pages" :key="p.table" class="page" data-testid="pp-page">
      <h1>{{ data?.title }}巡堂紀錄</h1>
      <p class="meta">
        {{ shortDate(data!.date) }} {{ p.period?.name }}<template v-if="p.period?.start">({{ p.period.start }}–{{ p.period.end }})</template>
        <template v-if="p.table"> {{ p.table }}</template>
        <template v-if="data?.note"> {{ data.note }}</template>
      </p>
      <table>
        <colgroup>
          <col style="width: 11%"><col style="width: 15%"><col style="width: 15%"><col style="width: 12%">
          <col style="width: 12%"><col style="width: 12%"><col>
        </colgroup>
        <thead>
          <tr><th>班級</th><th>科目</th><th>教師</th><th>教室</th><th>授課情形</th><th>學生學習</th><th>備註</th></tr>
        </thead>
        <tbody>
          <tr v-for="c in p.period?.cells" :key="c.target" data-testid="pp-row">
            <td>{{ c.name }}</td><td>{{ c.subject || '沒有課' }}</td><td>{{ c.teacher }}</td>
            <td>{{ c.room }}</td><td /><td /><td class="left">{{ c.note }}</td>
          </tr>
        </tbody>
      </table>
      <div class="foot">
        <div><div v-for="(l, k) in legendLines" :key="k">{{ l }}</div></div>
        <div class="sign">巡堂簽名:______________</div>
      </div>
    </section>
  </div>
</template>

<style scoped src="./patrolPrint.css"></style>
