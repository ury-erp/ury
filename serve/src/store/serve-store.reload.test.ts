import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../lib/menu-api', () => ({ getRestaurantMenu: vi.fn(async () => []) }))
vi.mock('../lib/pos-profile-api', () => ({
  getCombinedPosProfile: vi.fn(),
  getCurrencyInfo: vi.fn(),
}))

/** A fresh module instance stands for the page after a reload. */
async function reload() {
  vi.resetModules()
  return (await import('./serve-store')).useServeStore
}

describe('reload', () => {
  beforeEach(() => sessionStorage.clear())

  it('loads the last chosen counter', async () => {
    sessionStorage.setItem('ury_serve_counter', 'C2')
    const store = await reload()

    await store.getState().initializeApp()

    const { getCombinedPosProfile: fetched } = await import('../lib/pos-profile-api')
    expect(fetched).toHaveBeenCalledWith('C2')
  })

  it('falls back when the last counter is no longer allowed', async () => {
    sessionStorage.setItem('ury_serve_counter', 'GONE')
    const store = await reload()
    const { getCombinedPosProfile: fetched } = await import('../lib/pos-profile-api')
    vi.mocked(fetched).mockRejectedValueOnce(new Error('denied'))
    vi.mocked(fetched).mockResolvedValue({ name: 'C1' } as never)

    await store.getState().initializeApp()

    expect(store.getState().posProfile?.name).toBe('C1')
  })
})
