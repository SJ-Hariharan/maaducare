import { describe, expect, it, vi } from 'vitest'

const apiMock = vi.hoisted(() => vi.fn())
vi.mock('../api/client', () => ({ api: apiMock, ApiError: class ApiError extends Error { constructor(public status: number, public code: string) { super(code) } } }))

import { retryRecordingProcessing } from '../pages/farmer/RecordingResult'

describe('failed recording retry', () => {
  it('posts to the retry endpoint for the recording', async () => {
    apiMock.mockResolvedValueOnce({ id: 'r1' })
    await retryRecordingProcessing('r1')
    expect(apiMock).toHaveBeenCalledWith('/recordings/r1/retry', { method: 'POST' })
  })
})
