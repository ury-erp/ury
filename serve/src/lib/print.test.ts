import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { PosProfileCombined } from './pos-profile-api'

const printWithQz = vi.fn()

vi.mock('@ury/core', () => ({
  call: { post: vi.fn() },
  printWithQz: (...args: unknown[]) => printWithQz(...args),
}))

vi.mock('./invoice-api', async () => {
  const actual = await vi.importActual<typeof import('./invoice-api')>('./invoice-api')
  return {
    ...actual,
    getInvoicePrintHtml: vi.fn(async () => '<html />'),
    networkPrint: vi.fn(async () => 'Success'),
    selectNetworkPrinter: vi.fn(async () => 'Success'),
    printPosPage: vi.fn(async () => undefined),
    updatePrintStatus: vi.fn(async () => undefined),
    getBillPrintCopies: vi.fn(async () => 1),
    assertNetworkPrintSuccess: actual.assertNetworkPrintSuccess,
  }
})

import { printOrder } from './print'
import {
  assertNetworkPrintSuccess,
  getBillPrintCopies,
  networkPrint,
  printPosPage,
  updatePrintStatus,
} from './invoice-api'

describe('printOrder transports', () => {
  const baseProfile = {
    name: 'POS-PROFILE',
    print_format: 'POS Invoice',
    printer: 'Printer-1',
    cashier: 'cashier@example.com',
    multiple_cashier: 0,
    qz_host: null,
  } as unknown as PosProfileCombined

  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('uses print_pos_page for socket print and does not mark via qz_print_update', async () => {
    await printOrder({
      orderId: 'INV-1',
      posProfile: { ...baseProfile, print_type: 'socket' },
    })
    expect(printPosPage).toHaveBeenCalledWith('INV-1', 'POS Invoice')
    expect(updatePrintStatus).not.toHaveBeenCalled()
  })

  it('honors network Success without double-marking', async () => {
    await printOrder({
      orderId: 'INV-2',
      posProfile: { ...baseProfile, print_type: 'network' },
    })
    expect(networkPrint).toHaveBeenCalled()
    expect(updatePrintStatus).not.toHaveBeenCalled()
  })

  it('QZ path passes bill print copies to printWithQz', async () => {
    vi.mocked(getBillPrintCopies).mockResolvedValueOnce(3)
    await printOrder({
      orderId: 'INV-3',
      posProfile: { ...baseProfile, print_type: 'qz', qz_host: 'localhost' },
    })
    expect(getBillPrintCopies).toHaveBeenCalledWith('INV-3')
    expect(printWithQz).toHaveBeenCalledWith('localhost', '<html />', { copies: 3 })
  })

  it('QZ path defaults to one copy when getBillPrintCopies resolves 1', async () => {
    await printOrder({
      orderId: 'INV-4',
      posProfile: { ...baseProfile, print_type: 'qz', qz_host: 'localhost' },
    })
    expect(printWithQz).toHaveBeenCalledWith('localhost', '<html />', { copies: 1 })
  })

  it('assertNetworkPrintSuccess rejects printer failure strings', () => {
    expect(() => assertNetworkPrintSuccess('Failed to connect to the printer: down')).toThrow(
      /Failed to connect/
    )
    expect(() => assertNetworkPrintSuccess('Success')).not.toThrow()
  })
})
