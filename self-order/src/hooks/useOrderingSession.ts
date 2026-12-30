import { useCallback, useEffect, useRef, useState } from 'react'
import { createSendGuard, isServerAnswer, parseFrappeError } from '@ury/core'
import {
  addItems,
  bootstrap,
  createPaymentRequest,
  getCurrentOrder,
  getMenu,
  getStatus,
  getStoredContext,
  requestBill,
  type CustomerOrder,
  type MenuItem,
  type OrderingContext,
  type OrderStatus,
  type PaymentRequestResult,
} from '../lib/api'
import { getAvailabilityMessage, getItemAvailability } from '../lib/availability'

// Same keys api.ts uses internally for sessionStorage persistence. api.ts
// doesn't expose a clear function (only get/store), so resetSession clears
// them directly here rather than changing api.ts's exported surface.
const SESSION_KEY = 'ury_order_session'
const CONTEXT_KEY = 'ury_order_context'

// `comment` is the per-item note the backend accepts (`add_customer_items`'s
// `items[].comment`, see api.ts's `addItems`).
export interface CartEntry {
  item: MenuItem
  qty: number
  comment?: string
}

type Cart = Record<string, CartEntry>

// Screen state machine shared by all 4 layout shells (Mobile/Tablet/
// Landscape Kiosk/Portrait Kiosk) instead of a router — deliberate per the
// plan: react-router-dom is present in package.json but unused, and a
// single hook composed by every layout is simpler than a router shared
// across layout shells that each render a completely different chrome.
export type Screen = 'menu' | 'detail' | 'cart' | 'checkout' | 'status'

function useQueryToken(): string | null {
  const params = new URLSearchParams(window.location.search)
  return params.get('t')
}

/**
 * Owns all the stateful ordering logic shared across layouts: token
 * bootstrap, menu/order loading, cart management, order submission, and
 * bill requests. Layout components consume this hook and are responsible
 * only for rendering.
 *
 * Pass `initialContext` when the caller has already resolved a context
 * through some other bootstrap path (e.g. device-credential bootstrap for
 * a kiosk/tablet, done once in App.tsx before a layout is chosen) — this
 * skips the QR-token/session-resume bootstrap entirely and loads menu/order
 * directly against the given context, so a device only ever bootstraps once.
 */
export function useOrderingSession(initialContext?: OrderingContext) {
  const token = useQueryToken()
  const [context, setContext] = useState<OrderingContext | null>(null)
  const [menu, setMenu] = useState<MenuItem[]>([])
  const [order, setOrder] = useState<CustomerOrder | null>(null)
  const [orderStatus, setOrderStatus] = useState<OrderStatus | null>(null)
  const [cart, setCart] = useState<Cart>({})
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [billRequested, setBillRequested] = useState(false)
  const [paymentRequest, setPaymentRequest] = useState<PaymentRequestResult | null>(null)
  const [payingOnline, setPayingOnline] = useState(false)
  const [screen, setScreen] = useState<Screen>('menu')
  // The item a `detail` screen should render for — set by goToDetail,
  // cleared whenever navigation leaves `detail` so a stale item never
  // lingers into the next detail visit.
  const [detailItemCode, setDetailItemCode] = useState<string | null>(null)
  const sendGuard = useRef(createSendGuard())

  const loadOrder = useCallback(async (session: string) => {
    const current = await getCurrentOrder(session)
    setOrder(current)
  }, [])

  const init = useCallback(async () => {
    setLoading(true)
    try {
      let ctx: OrderingContext
      if (initialContext) {
        ctx = initialContext
      } else if (token) {
        ctx = await bootstrap(token)
      } else {
        const storedContext = getStoredContext()
        if (storedContext) {
          // No fresh token in the URL (e.g. a bookmarked/refreshed page)
          // — reuse the full context saved at bootstrap time, not just
          // the session token, so capabilities/table/layout survive a
          // refresh too. The backend still rejects the session once it
          // actually expires.
          ctx = storedContext
        } else {
          setError('This link is missing an ordering code. Please rescan the QR code on your table.')
          setLoading(false)
          return
        }
      }
      setContext(ctx)
      const menuResponse = await getMenu(ctx.session)
      setMenu(menuResponse.items.filter((item) => !item.disabled))
      await loadOrder(ctx.session)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load the menu. Please rescan the QR code.')
    } finally {
      setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialContext, token])

  useEffect(() => {
    init()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  /**
   * Manual "start a fresh order" action — the MVP alternative to an
   * auto-idle-reset timer (not wired up yet). Always clears the cart and
   * any in-memory order/payment/bill state, and always clears both
   * sessionStorage keys so a stale session/context can never leak into the
   * next customer.
   *
   * For device-bootstrapped sessions (kiosk/tablet — `initialContext` was
   * passed to the hook) there's a durable device credential behind the
   * context, so we can immediately re-bootstrap a fresh session via `init`
   * without sending the customer back through a QR scan.
   *
   * For QR/link-based sessions there is no device credential to re-derive
   * a session from — clearing storage here means the next `init` run finds
   * neither a token override nor a stored context, so the hook falls back
   * to its normal "missing ordering code" error state and the customer (or
   * staff) must rescan/re-open the link. That is the correct outcome, not
   * a bug: a QR session's only source of truth is the token in the URL.
   */
  const resetSession = useCallback(() => {
    sessionStorage.removeItem(SESSION_KEY)
    sessionStorage.removeItem(CONTEXT_KEY)
    setCart({})
    setOrder(null)
    setOrderStatus(null)
    setBillRequested(false)
    setPaymentRequest(null)
    setPayingOnline(false)
    setSubmitting(false)
    setError(null)
    setContext(null)
    setMenu([])
    setScreen('menu')
    setDetailItemCode(null)
    init()
  }, [init])

  function addToCart(
    item: MenuItem,
    options?: { comment?: string },
  ) {
    setCart((prev) => {
      const existing = prev[item.item]
      return {
        ...prev,
        [item.item]: {
          item,
          qty: (existing?.qty ?? 0) + 1,
          comment: options?.comment ?? existing?.comment,
        },
      }
    })
  }

  // --- screen navigation -----------------------------------------------
  function goToMenu() {
    setDetailItemCode(null)
    setScreen('menu')
  }

  function goToDetail(itemCode: string) {
    setDetailItemCode(itemCode)
    setScreen('detail')
  }

  function goToCart() {
    setScreen('cart')
  }

  function goToCheckout() {
    setScreen('checkout')
  }

  // Order status (session_status/invoice/billed/submitted/open_requests) is
  // fetched from the real `get_order_status` endpoint rather than derived
  // from `CustomerOrder` — `open_requests` (service requests) has no
  // equivalent on `CustomerOrder` and can't be reconstructed client-side.
  const loadStatus = useCallback(async () => {
    if (!context) return
    try {
      const latest = await getStatus(context.session)
      setOrderStatus(latest)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load order status.')
    }
  }, [context])

  function goToStatus() {
    setScreen('status')
    loadStatus()
  }

  function decrementCart(itemCode: string) {
    setCart((prev) => {
      const existing = prev[itemCode]
      if (!existing) return prev
      if (existing.qty <= 1) {
        const rest = { ...prev }
        delete rest[itemCode]
        return rest
      }
      return { ...prev, [itemCode]: { ...existing, qty: existing.qty - 1 } }
    })
  }

  const cartItems = Object.values(cart)
  const cartCount = cartItems.reduce((sum, entry) => sum + entry.qty, 0)
  const cartTotal = cartItems.reduce((sum, entry) => sum + entry.qty * entry.item.rate, 0)

  // Returns whether the order actually reached the backend, so callers can
  // gate post-submit navigation (e.g. to the status screen) on real success
  // instead of on the promise merely settling — this function intentionally
  // never rethrows (errors are surfaced via `error` state for the checkout
  // screen to render inline), so a caller doing `submitCart().then(...)`
  // without checking this return value would navigate to "Order confirmed"
  // even when submission failed.
  async function submitCart(): Promise<boolean> {
    if (!context || cartItems.length === 0 || !sendGuard.current.tryAcquire()) return false
    setSubmitting(true)
    setError(null)
    try {
      // Live (skipCache) re-check right before order-confirmation — the
      // display-only availability cache used while browsing the menu
      // (MenuGrid, ~30s TTL) is too stale to trust at submit time. Mirrors
      // ProductDialog.handleAddToOrder()'s pre-submit check in the main POS
      // app (pos frontend, ProductDialog.tsx) against the same
      // getItemAvailability(..., { skipCache: true }) contract documented
      // in lib/availability.ts.
      if (context.branch && context.company) {
        for (const entry of cartItems) {
          const availability = await getItemAvailability(
            { item_code: entry.item.item, branch: context.branch, company: context.company },
            { skipCache: true },
          )
          if (!availability.sellable) {
            setError(`${entry.item.item_name}: ${getAvailabilityMessage(availability.reason_code)}`)
            return false
          }
        }
      }

      const payload = cartItems.map((entry) => ({
        item: entry.item.item,
        qty: entry.qty,
        comment: entry.comment,
      }))
      // The same cart keeps the same id until the server answers, so sending it
      // again after a lost reply does not add it twice.
      const requestId = sendGuard.current.requestIdFor({ session: context.session, items: payload })
      const updated = await addItems(context.session, payload, requestId)
      sendGuard.current.settle()
      setOrder(updated)
      setCart({})
      return true
    } catch (err) {
      // The SDK rejects with a plain object, not an Error. Show only the messages
      // the server wrote for users, never a raw exception.
      const { _server_messages } = (err ?? {}) as { _server_messages?: string }
      setError(
        err instanceof Error
          ? err.message
          : parseFrappeError({ _server_messages }, 'Could not place the order. Please try again.'),
      )
      if (isServerAnswer(err)) {
        sendGuard.current.settle()
      } else {
        // The order may have arrived: show the guest what is already on it.
        await loadOrder(context.session).catch(() => undefined)
      }
      return false
    } finally {
      sendGuard.current.release()
      setSubmitting(false)
    }
  }

  async function handleRequestBill() {
    if (!context) return
    try {
      await requestBill(context.session)
      setBillRequested(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not request the bill. Please ask staff for help.')
    }
  }

  async function payOnline() {
    if (!context) return
    setPayingOnline(true)
    setError(null)
    try {
      const result = await createPaymentRequest(context.session)
      setPaymentRequest(result)
      if (result.payment_url) {
        window.location.href = result.payment_url
      }
    } catch (err) {
      // Includes the graceful "online payment isn't set up yet" case from
      // the backend — surfaced as a normal error message, not a crash.
      setError(err instanceof Error ? err.message : 'Could not start online payment. Please pay at the counter.')
    } finally {
      setPayingOnline(false)
    }
  }

  return {
    context,
    menu,
    order,
    orderStatus,
    cart,
    loading,
    submitting,
    error,
    billRequested,
    paymentRequest,
    payingOnline,
    addToCart,
    decrementCart,
    submitCart,
    handleRequestBill,
    payOnline,
    resetSession,
    cartItems,
    cartCount,
    cartTotal,
    // Screen state machine
    screen,
    setScreen,
    detailItemCode,
    goToMenu,
    goToDetail,
    goToCart,
    goToCheckout,
    goToStatus,
  }
}
