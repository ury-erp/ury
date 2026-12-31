import { beforeEach, describe, expect, it, vi } from 'vitest'
import { call, db } from '@ury/core'
import { getRooms, getVacantTablesForBranch } from './table-api'

vi.mock('@ury/core', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@ury/core')>()),
  db: { getDocList: vi.fn() },
  call: { get: vi.fn() },
}))

describe('rooms of the counter', () => {
  beforeEach(() => {
    vi.mocked(db.getDocList).mockReset().mockResolvedValue([])
    vi.mocked(call.get).mockReset().mockResolvedValue({ message: [{ name: 'Garden', branch: 'Main' }] })
  })

  it('asks the server for the rooms the user may use', async () => {
    await expect(getRooms('Main')).resolves.toEqual([{ name: 'Garden', branch: 'Main' }])
    expect(call.get).toHaveBeenCalledWith('ury.ury_pos.api.getRoom', { branch: 'Main' })
  })

  it('offers transfer tables of those rooms only', async () => {
    await getVacantTablesForBranch('Main')
    expect(vi.mocked(db.getDocList).mock.calls[0][1]?.filters).toContainEqual(['restaurant_room', 'in', ['Garden']])
  })
})
