import { beforeEach, describe, expect, it, vi } from 'vitest'
import { db } from '@ury/core'
import { getRooms } from './table-api'

vi.mock('@ury/core', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@ury/core')>()),
  db: { getDocList: vi.fn() },
}))

describe('getRooms', () => {
  beforeEach(() => {
    vi.mocked(db.getDocList).mockReset().mockResolvedValue([])
  })

  it('requests disabled status and only enabled rooms for the branch', async () => {
    await getRooms('Main')

    expect(db.getDocList).toHaveBeenCalledWith('URY Room', {
      fields: ['name', 'branch', 'disabled'],
      filters: [['branch', 'like', 'Main'], ['disabled', '=', 0]],
      limit: 0,
      asDict: true,
    })
  })
})
