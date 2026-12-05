<script setup lang="ts">
// 上課日對調的檢查結果(v1.7.10):對調之後不能來的老師、沒地方上的課;那兩天已經登記的調代課
import { NSpace, NTag, NText } from 'naive-ui'
import type { DaySwapCheck } from '@/api/daySwaps'

defineProps<{ check: DaySwapCheck }>()
</script>

<template>
  <n-space vertical size="small" data-testid="dswap-problems">
    <n-text v-if="check.problems.length" strong>對調之後要另外安排(老師不能來、課沒地方上):</n-text>
    <n-tag v-for="p in check.problems" :key="p" type="error" class="wrap">{{ p }}</n-tag>
    <n-text v-if="check.conflicts.length" strong>
      那兩天已經登記的請假與調課,是照原本的課表列的,系統沒有自動更改:
      請到「調代課處理」把那幾張假銷假後重新登記、調課撤回後重新安排。
    </n-text>
    <n-tag v-for="c in check.conflicts" :key="c" type="warning" class="wrap">{{ c }}</n-tag>
  </n-space>
</template>

<style scoped>
.wrap { white-space: normal; height: auto; padding: 4px 8px; }
</style>
