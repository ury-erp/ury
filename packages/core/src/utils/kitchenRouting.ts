/** Dishes of a `sync_order` reply that are on the bill but reached no kitchen unit. */
export function itemsNotSentToKitchen(reply: unknown): string[] {
  const items = (reply as { items_not_sent_to_kitchen?: unknown } | null | undefined)?.items_not_sent_to_kitchen;
  return Array.isArray(items) ? items : [];
}
