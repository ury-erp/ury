import { describe, expect, it } from 'vitest'
import { createSendGuard, isServerAnswer } from './sendGuard'

describe('createSendGuard', () => {
  it('refuses a second send while the first is running', () => {
    const guard = createSendGuard()
    expect(guard.tryAcquire()).toBe(true)
    expect(guard.tryAcquire()).toBe(false)
  })

  it('accepts a send again once released', () => {
    const guard = createSendGuard()
    guard.tryAcquire()
    guard.release()
    expect(guard.tryAcquire()).toBe(true)
  })

  it('refuses a double tap in the same tick, before any state would change', () => {
    const guard = createSendGuard()
    const taps = [guard.tryAcquire(), guard.tryAcquire(), guard.tryAcquire()]
    expect(taps).toEqual([true, false, false])
  })

  it('reuses the request id for an identical payload until settled', () => {
    const guard = createSendGuard()
    const first = guard.requestIdFor({ table: 'T1', items: [1] })
    expect(guard.requestIdFor({ table: 'T1', items: [1] })).toBe(first)
  })

  it('issues a new request id when the payload changes', () => {
    const guard = createSendGuard()
    const first = guard.requestIdFor({ table: 'T1', items: [1] })
    expect(guard.requestIdFor({ table: 'T1', items: [1, 2] })).not.toBe(first)
  })

  it('issues a new request id after the server has answered', () => {
    const guard = createSendGuard()
    const first = guard.requestIdFor({ table: 'T1' })
    guard.settle()
    expect(guard.requestIdFor({ table: 'T1' })).not.toBe(first)
  })
})

describe('isServerAnswer', () => {
  it('is true when the server rejected the send', () => {
    expect(isServerAnswer({ httpStatus: 417, exception: 'ValidationError' })).toBe(true)
    expect(isServerAnswer({ httpStatus: 500, exception: 'TypeError' })).toBe(true)
  })

  it('is false when the send may still have landed', () => {
    // frappe-js-sdk shape for a dropped connection: no response, empty exception.
    expect(isServerAnswer({ httpStatus: 0, message: 'Network Error', exception: '' })).toBe(false)
    expect(isServerAnswer({ httpStatus: 504, exception: '' })).toBe(false)
    expect(isServerAnswer(new TypeError('Failed to fetch'))).toBe(false)
    expect(isServerAnswer(null)).toBe(false)
  })
})
