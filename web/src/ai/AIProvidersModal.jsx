import { useEffect, useState } from 'react'

import * as api from '../api.js'
import ConnectClaudeModal from '../auth/ConnectClaudeModal.jsx'
import { ClaudeLogo, IconCheck, IconEye, IconEyeOff, IconX } from '../components/icons.jsx'

export default function AIProvidersModal({ status, onClose, onChanged }) {
  const [current, setCurrent] = useState(status)
  const [apiKey, setApiKey] = useState('')
  const [showKey, setShowKey] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [showClaude, setShowClaude] = useState(false)
  const [geminiModel, setGeminiModel] = useState(() => {
    try {
      return localStorage.getItem('st.agentModel.gemini.v1') || ''
    } catch {
      return ''
    }
  })

  const refresh = async () => {
    const value = await api.getAIProviders()
    setCurrent(value)
    onChanged?.(value)
    return value
  }

  useEffect(() => {
    refresh().catch(() => {})
  }, [])

  const gemini = current?.providers?.gemini || {}
  const claude = current?.providers?.claude || {}
  const geminiModels = gemini.models || []

  useEffect(() => {
    if (geminiModels.length && !geminiModels.some(item => item.id === geminiModel)) {
      setGeminiModel(geminiModels[0].id)
    }
  }, [geminiModel, geminiModels])

  function chooseGeminiModel(model) {
    setGeminiModel(model)
    try {
      localStorage.setItem('st.agentModel.gemini.v1', model)
    } catch { /* best effort */ }
    window.dispatchEvent(new CustomEvent('opennolan-ai-model', { detail: model }))
  }

  async function action(name, run) {
    setBusy(name)
    setError('')
    setMessage('')
    try {
      await run()
      await refresh()
    } catch (err) {
      setError(String(err.message || err))
    } finally {
      setBusy('')
    }
  }

  function googleOAuth() {
    action('oauth', async () => {
      const result = await api.startGoogleOAuth()
      window.open(result.url, '_blank', 'noopener,noreferrer')
      setMessage('Finish sign-in in your browser, then return here.')
    })
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="modal ai-providers-modal" onClick={event => event.stopPropagation()}>
        <div className="env-head">
          <div className="env-head-text">
            <h3>AI Providers</h3>
            <div className="env-sub">
              Choose the agent that plans and edits. The editor works without an AI account.
            </div>
          </div>
          <button className="am-close" onClick={onClose} aria-label="Close"><IconX /></button>
        </div>

        {error && <div className="modal-err">{error}</div>}
        {message && <div className="provider-note"><IconCheck size={14} /> {message}</div>}

        <label className="modal-field provider-default">
          Default AI provider
          <select
            value={current?.default_provider || 'local'}
            onChange={event => action('default', () => api.setDefaultAIProvider(event.target.value))}
          >
            <option value="local">Local / no AI</option>
            {Object.values(current?.providers || {}).filter(item => item.configured).map(item => (
              <option key={item.id} value={item.id}>{item.label || item.id}</option>
            ))}
          </select>
        </label>

        <section className="provider-card provider-google">
          <div className="provider-card-head">
            <div className="provider-mark google-mark">G</div>
            <div>
              <h4>Google Gemini</h4>
              <p>
                {gemini.oauth_connected
                  ? gemini.account?.email || 'Google connected'
                  : 'Official Google OAuth for Gemini API'}
              </p>
            </div>
            <span className={`provider-status ${gemini.oauth_connected ? 'ok' : ''}`}>
              {gemini.oauth_connected ? 'Signed in' : 'Not signed in'}
            </span>
          </div>
          {gemini.oauth_connected ? (
            <button onClick={() => action('oauth-disconnect', () => api.disconnectGemini('oauth'))}>
              Sign out and revoke access
            </button>
          ) : (
            <button
              className="btn-primary"
              disabled={!gemini.oauth_available || busy === 'oauth'}
              onClick={googleOAuth}
            >
              Sign in with Google
            </button>
          )}
          {!gemini.oauth_available && (
            <p className="provider-help">
              Add a Google Desktop OAuth client ID to enable browser sign-in.
            </p>
          )}
        </section>

        <section className="provider-card">
          <div className="provider-card-head">
            <div className="provider-mark api-mark">API</div>
            <div>
              <h4>Gemini API</h4>
              <p>API key from Google AI Studio, protected by Windows DPAPI.</p>
            </div>
            <span className={`provider-status ${gemini.api_key_configured ? 'ok' : ''}`}>
              {gemini.api_key_configured ? 'Connected' : 'Not connected'}
            </span>
          </div>
          <label className="modal-field">
            Gemini API key
            <span className="secret-wrap">
              <input
                type={showKey ? 'text' : 'password'}
                value={apiKey}
                onChange={event => setApiKey(event.target.value)}
                autoComplete="off"
              />
              <button type="button" className="secret-eye" onClick={() => setShowKey(value => !value)}>
                {showKey ? <IconEyeOff /> : <IconEye />}
              </button>
            </span>
          </label>
          <div className="provider-actions">
            <button
              className="btn-primary"
              disabled={!apiKey.trim() || busy === 'api-key'}
              onClick={() => action('api-key', async () => {
                await api.connectGeminiApiKey(apiKey.trim())
                setApiKey('')
                setMessage('Gemini API key connected.')
              })}
            >
              Connect API key
            </button>
            <button onClick={() => action('test', async () => {
              const result = await api.testGeminiConnection()
              setMessage(`Connection successful. ${result.model_count} models available.`)
            })}>
              Test connection
            </button>
            {gemini.api_key_configured && (
              <button onClick={() => action(
                'api-key-disconnect',
                () => api.disconnectGemini('api_key'),
              )}>
                Remove API key
              </button>
            )}
          </div>
          {geminiModels.length > 0 && (
            <label className="modal-field">
              Gemini model
              <select value={geminiModel} onChange={event => chooseGeminiModel(event.target.value)}>
                {geminiModels.map(item => (
                  <option key={item.id} value={item.id}>{item.label || item.id}</option>
                ))}
              </select>
            </label>
          )}
          <p className="provider-help">
            Gemini API uses Google Cloud project quota. Google AI Plus does not grant unlimited
            third-party API usage. Billing is never enabled automatically. Connection testing
            sends one minimal model request and may consume a small amount of quota.{' '}
            <a href="https://aistudio.google.com/docs/billing" target="_blank" rel="noreferrer">Pricing and billing</a>
          </p>
        </section>

        <section className="provider-card">
          <div className="provider-card-head">
            <ClaudeLogo size={28} />
            <div>
              <h4>Claude</h4>
              <p>Existing Claude Agent SDK connection.</p>
            </div>
            <span className={`provider-status ${claude.connected ? 'ok' : ''}`}>
              {claude.connected ? 'Connected' : 'Not connected'}
            </span>
          </div>
          <button onClick={() => setShowClaude(true)}>
            {claude.connected ? 'Manage Claude' : 'Connect Claude'}
          </button>
        </section>

      </div>
      {showClaude && (
        <ConnectClaudeModal
          initialStatus={claude}
          onClose={() => setShowClaude(false)}
          onConnected={() => {
            setShowClaude(false)
            refresh().catch(() => {})
          }}
        />
      )}
    </div>
  )
}
