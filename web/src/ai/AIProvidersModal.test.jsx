import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import AIProvidersModal from './AIProvidersModal.jsx'

vi.mock('../api.js', () => ({
  connectGeminiApiKey: vi.fn(),
  disconnectGemini: vi.fn(),
  getAIProviders: vi.fn(),
  setDefaultAIProvider: vi.fn(),
  startGoogleOAuth: vi.fn(),
  testGeminiConnection: vi.fn(),
}))

import * as api from '../api.js'

const localStatus = {
  mode: 'local',
  default_provider: null,
  editor_available: true,
  providers: {
    gemini: { id: 'gemini', label: 'Google Gemini', configured: false, oauth_available: false },
    claude: { id: 'claude', label: 'Claude', configured: false },
  },
}

describe('AIProvidersModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    api.getAIProviders.mockResolvedValue(localStatus)
  })

  it('explains local mode and disables unsupported Google OAuth', async () => {
    render(<AIProvidersModal status={localStatus} onClose={() => {}} onChanged={() => {}} />)

    expect(screen.getByText(/editor works without an AI account/i)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /sign in with google/i })).toBeDisabled()
    expect(screen.getByText(/Google Cloud project quota/i)).toBeInTheDocument()
  })

  it('saves a Gemini API key through the provider endpoint', async () => {
    api.connectGeminiApiKey.mockResolvedValue({ connected: true })
    api.getAIProviders
      .mockResolvedValueOnce(localStatus)
      .mockResolvedValueOnce({ ...localStatus, mode: 'ai' })
    render(<AIProvidersModal status={localStatus} onClose={() => {}} onChanged={() => {}} />)

    fireEvent.change(screen.getByLabelText(/Gemini API key/i), {
      target: { value: 'AIza-test' },
    })
    fireEvent.click(screen.getByRole('button', { name: /connect api key/i }))

    await waitFor(() => expect(api.connectGeminiApiKey).toHaveBeenCalledWith('AIza-test'))
  })

  it('stores a selected live Gemini model', async () => {
    const connected = {
      ...localStatus,
      providers: {
        ...localStatus.providers,
        gemini: {
          id: 'gemini',
          label: 'Google Gemini',
          configured: true,
          connected: true,
          api_key_configured: true,
          oauth_connected: false,
          models: [
            { id: 'gemini-fast', label: 'Gemini Fast' },
            { id: 'gemini-pro', label: 'Gemini Pro' },
          ],
        },
      },
    }
    api.getAIProviders.mockResolvedValue(connected)
    render(<AIProvidersModal status={connected} onClose={() => {}} onChanged={() => {}} />)

    expect(screen.getByText('Not signed in')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /remove api key/i })).toBeInTheDocument()
    fireEvent.change(await screen.findByLabelText(/Gemini model/i), {
      target: { value: 'gemini-pro' },
    })

    expect(localStorage.getItem('st.agentModel.gemini.v1')).toBe('gemini-pro')
  })
})
