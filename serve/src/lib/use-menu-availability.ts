import { useEffect, useRef, useState } from 'react'
import { getItemAvailability, type ItemAvailability } from './availability-api'

export type AvailabilityTier = 0 | 1 | 2

/**
 * Sort tier of an item:
 * - 0: available, or availability unknown (fail-open, never hidden below)
 * - 1: sold out (PLAN_EXHAUSTED / FG_OUT_OF_STOCK)
 * - 2: temporarily unavailable (any other reason)
 */
export function getAvailabilityTier(availability?: ItemAvailability | null): AvailabilityTier {
  if (!availability) return 0
  const isUnavailable =
    !availability.sellable ||
    (availability.available_qty != null && availability.available_qty <= 0)
  if (!isUnavailable) return 0
  const reason = availability.reason_code
  return reason === 'PLAN_EXHAUSTED' || reason === 'FG_OUT_OF_STOCK' ? 1 : 2
}

/** Available first, then sold out, then temporarily unavailable; alphabetical inside a tier. */
export function sortMenuItemsByAvailability<T extends { item: string; name: string }>(
  items: T[],
  availabilityMap: Record<string, ItemAvailability>
): T[] {
  return [...items].sort((a, b) => {
    const tierA = getAvailabilityTier(availabilityMap[a.item])
    const tierB = getAvailabilityTier(availabilityMap[b.item])
    if (tierA !== tierB) return tierA - tierB
    return a.name.localeCompare(b.name, undefined, { sensitivity: 'base' })
  })
}

const CHECK_CONCURRENCY = 8

async function runWithConcurrency<T, R>(
  items: T[],
  limit: number,
  worker: (item: T) => Promise<R>
): Promise<R[]> {
  const results: R[] = new Array(items.length)
  let cursor = 0
  const lanes = Array.from({ length: Math.max(1, Math.min(limit, items.length)) }, async () => {
    while (cursor < items.length) {
      const current = cursor++
      results[current] = await worker(items[current])
    }
  })
  await Promise.all(lanes)
  return results
}

/** Loads availability for the menu once per item set (the card reads the same cache). */
export function useMenuAvailability(
  items: Array<{ item: string }>,
  branch?: string,
  company?: string
): Record<string, ItemAvailability> {
  const [availabilityMap, setAvailabilityMap] = useState<Record<string, ItemAvailability>>({})
  const fetchIdRef = useRef(0)
  const fetchedKeyRef = useRef('')

  const itemCodes = Array.from(new Set(items.map((i) => i.item).filter(Boolean))).sort()
  const itemsKey = itemCodes.join(',')

  useEffect(() => {
    const fetchId = ++fetchIdRef.current

    if (!branch || !company || itemCodes.length === 0) {
      // The menu is emptied and reloaded with the same items after an order:
      // forget the fetched key with the map so that reload refetches.
      fetchedKeyRef.current = ''
      setAvailabilityMap((prev) => (Object.keys(prev).length > 0 ? {} : prev))
      return
    }

    const key = `${branch}:${company}:${itemsKey}`
    if (fetchedKeyRef.current === key) return
    fetchedKeyRef.current = key

    void runWithConcurrency(itemCodes, CHECK_CONCURRENCY, async (item_code) => {
      try {
        return [item_code, await getItemAvailability({ item_code, branch, company })] as const
      } catch {
        return [item_code, null] as const
      }
    }).then((results) => {
      if (fetchId !== fetchIdRef.current) return
      const next: Record<string, ItemAvailability> = {}
      for (const [code, result] of results) if (result) next[code] = result
      setAvailabilityMap(next)
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [itemsKey, branch, company])

  return availabilityMap
}
