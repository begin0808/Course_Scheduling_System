// 基礎資料清單的「調整順序」(v1.9.15):每列的 ↑ ↓,以及編輯視窗的「排第幾個」。
// 教師、科目、場地在整份清單裡移動;班級只在同一年級裡移動(班級一律先依年級排)。
import type { Ref } from 'vue'
import { useMessage } from 'naive-ui'
import type { ApiError } from '@/api/client'
import { movedIds, setSortOrder } from '@/api/basedata'
import type { SortKind } from '@/api/basedata'

export function useReorder<T extends { id: number }>(
  kind: SortKind,
  items: Ref<T[]>,
  reload: () => Promise<void>,
  sameGroup?: (a: T, b: T) => boolean,
) {
  const message = useMessage()

  function group(id: number): T[] {
    const me = items.value.find((x) => x.id === id)
    if (!me) return []
    return sameGroup ? items.value.filter((x) => sameGroup(x, me)) : items.value
  }
  /** 在自己那一組裡排第幾個(從 1 開始) */
  function positionOf(id: number): number {
    return group(id).findIndex((x) => x.id === id) + 1
  }
  function groupSize(id: number): number {
    return group(id).length
  }
  function canMove(id: number, delta: number): boolean {
    const pos = positionOf(id) - 1 + delta
    return pos >= 0 && pos < groupSize(id)
  }

  /** 移到第 position 個(從 1 開始);沒有變動就不送 */
  async function moveTo(id: number, position: number): Promise<void> {
    const ids = movedIds(items.value, id, position - 1, sameGroup)
    if (!ids) return
    try {
      await setSortOrder(kind, ids)
      await reload()
    } catch (e) {
      message.error((e as ApiError).detail || '調整順序失敗')
    }
  }
  function move(id: number, delta: number): Promise<void> {
    return moveTo(id, positionOf(id) + delta)
  }

  return { positionOf, groupSize, canMove, move, moveTo }
}
