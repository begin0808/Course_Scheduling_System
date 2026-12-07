/** 清單重新載入後,原本選的那一項還在就留著,不在了才換成第一項(v1.8.4)。 */
export function keepSelection<T extends { id: number }>(items: T[], current: number | null): number | null {
  return items.some((x) => x.id === current) ? current : (items[0]?.id ?? null)
}
