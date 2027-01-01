import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getPatrolAccess } from '@/api/patrol'
import type { PatrolAccess } from '@/api/patrol'

/** 目前使用者能不能巡堂(v1.9.22)。學校沒開放時選單不出現「巡堂」。 */
export const usePatrolStore = defineStore('patrol', () => {
  const access = ref<PatrolAccess | null>(null)

  async function fetch(): Promise<void> {
    try {
      access.value = await getPatrolAccess()
    } catch {
      access.value = null // 取不到就不顯示,不影響其他功能
    }
  }
  return { access, fetch }
})
