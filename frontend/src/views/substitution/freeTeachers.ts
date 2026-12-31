// 空堂查詢的篩選(v1.9.21)

import type { FreeReport, FreeTeacher } from '@/api/substitutionLog'

/** 這一天有空的老師任教的科目(供篩選) */
export function subjectsOf(report: FreeReport | null): string[] {
  const all = new Set<string>()
  for (const s of report?.sections ?? []) {
    for (const p of s.periods) {
      for (const t of p.free) t.subjects.forEach((x) => all.add(x))
    }
  }
  return [...all]
}

export function pickFree(
  free: FreeTeacher[], subject: string | null, atSchoolOnly: boolean,
): FreeTeacher[] {
  return free.filter((t) =>
    (!subject || t.subjects.includes(subject)) && (!atSchoolOnly || t.at_school))
}

/** 「陳師(國文、閱讀)· 外聘 · 原本的課停課(校慶)」 */
export function freeLabel(t: FreeTeacher): string {
  const name = t.subjects.length ? `${t.name}(${t.subjects.join('、')})` : t.name
  return [name, t.is_external ? '外聘' : '', t.note].filter(Boolean).join(' · ')
}
