# POS modes

The register (`/pos/register`) has five layouts. All of them use the same orders, prices, permissions and
payment code. Only the screen differs.

| Mode | For |
| --- | --- |
| Tiles | Default for new POS Profiles. Large item tiles and the bill on the right. Managers can arrange the tiles. |
| Classic | Everything on one screen: open bills, bill, dense item keys, courses, order types and payment. |
| Keyboard | Fast typing. Type a code or name, `3*name` adds three, function keys and Alt keys do the rest. |
| Floor | Starts from the table plan. Counter orders have their own button. |
| Standard | The screen from before this change. |

## Choosing a mode

- **POS Profile → POS Mode** sets the default. Existing profiles stay on Standard; new ones get Tiles.
- If the profile allows it, staff can pick another mode for their own device in POS **Settings**. The choice is
  kept per site, profile and user.

## Rules every mode shares

- Sending, editing, splitting, merging, transferring, cancelling, discounts, loyalty, split payment and change
  all run through `pos/src/register/engine/`. The server checks permissions again.
- Only roles allowed for billing on the POS Profile can take payment. A profile without billing roles lets everyone.
- While a payment runs, the bill cannot be changed, closed or swapped.
- A payment by card or other non-cash modes cannot be more than the amount due. Change comes from cash. This check
  needs a mode of payment named `Cash`; without one it is skipped.
- Totals before sending come from the server, with the same tax and rounding as the saved bill.

## Adding or changing a mode

1. Add the layout under `pos/src/register/modes/<name>/` and register it in `modes/index.ts`.
2. Use the hooks in `engine/` (`useMenu`, `useItemTap`, `useBill`, `useSendOrder`, `useBillActions`, `usePayment`)
   and the parts in `engine/components/`. A mode never calls the server itself; `modes/no-direct-api.test.ts` checks.
3. New text needs a key in all locales (en, ar, fr, es); `pos/src/i18n/used-keys.test.ts` checks.
