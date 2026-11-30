// ChatPanel — the agent conversation view. Presentational: all state + handlers come from a
// `chat` bundle (see useAgentChat). Rendered by BOTH the pipeline window (App) and the editor
// (Studio) so the agent window is identical in both places. `className` lets the editor restyle
// it inside a resizable panel without forking the markup.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { marked } from 'marked'
import { TOOL_ICON, formatToolInput, AGENT_MODELS, DEFAULT_MODEL } from './chatUtils.js'
import {
  flattenCandidates, mentionQuery, rankCandidates, applyMention, pruneMentions, MENTION_GROUPS,
} from './mentions.js'
import { track } from '../analytics/track.js'

// A bucket, not a raw count: "did the search find anything" is the question, and an exact
// result count is a fingerprint of the user's asset library.
function bucketCount(n) {
  if (!n) return '0'
  if (n < 5) return '1-5'
  if (n < 20) return '5-20'
  return '20+'
}
import * as api from '../api.js'
import { IconAlert, IconKey, IconEye, IconEyeOff, IconBrain, IconTool, IconMovie, IconChevron, IconFolder } from '../components/icons.jsx'
import CapabilityInstall from '../CapabilityInstall.jsx'

// Group heading + icon for a mention candidate's bucket. Icons, never emoji (RULES.md).
const GROUP_LABEL = Object.fromEntries(MENTION_GROUPS.map(g => [g.key, g.label]))
const GROUP_ICON = { assets: IconFolder, agent: IconBrain, renders: IconMovie }

// Configure marked for safe, compact output
marked.setOptions({ breaks: true, gfm: true })

export default function ChatPanel({ chat, disabled = false, className = '', auth, onReconnect }) {
  const {
    projectId,
    messages, input, setInput, busy,
    pendingConfirm, pendingQuestion, pendingKeyRequest, pendingCapability, renderingStage, toolResults,
    threads, activeThread, provider, setProvider, models = [], model = DEFAULT_MODEL, setModel,
    send, stop, newChat, loadThread, resolveConfirm, answerQuestion, provideKey, skipKeyRequest,
    resolveCapability,
  } = chat

  const endRef = useRef(null)
  const msgsRef = useRef(null)
  const stickRef = useRef(true)        // auto-scroll only while parked at the bottom
  const taRef = useRef(null)

  // Per-turn cost is the SDK's token spend, computed at API rates. It's only real money the user
  // pays when they're billed per-token — i.e. BYOK (`method: 'api_key'`). Under a Claude
  // subscription ('oauth') or a logged-in CLI ('cli') the agent runs on the user's plan and isn't
  // charged per-token, so the number would be a misleading notional figure — hide it there.
  const selectedProvider = auth?.providers?.[provider]
  const effectiveModels = models.length ? models : AGENT_MODELS
  const showCost = selectedProvider?.auth_method === 'api_key'
    || selectedProvider?.method === 'api_key'
    || auth?.method === 'api_key'

  const [atBottom, setAtBottom] = useState(true)

  // ── `@` asset mentions (OPN-27) ────────────────────────────────────────────────────
  // The textarea stays plain text. What the user PICKS is kept alongside as structured
  // refs and posted as a `mentions[]` sidecar, because the server — not the agent — has
  // to turn a project-relative path into a verified absolute one (the agent's cwd is the
  // code root). Nothing ever re-parses the prose.
  const [candidates, setCandidates] = useState([])
  const [caret, setCaret] = useState(0)
  const [active, setActive] = useState(0)
  const [dismissed, setDismissed] = useState(false)  // Escape closes until the query changes
  const [refs, setRefs] = useState([])               // the sidecar, pruned as the draft is edited
  const pendingCaret = useRef(null)

  const range = useMemo(() => mentionQuery(input, caret), [input, caret])
  const results = useMemo(
    () => (range ? rankCandidates(candidates, range.query) : []),
    [range, candidates],
  )
  // Zero results closes the menu, so Enter is never dead. Busy/disabled never opens it.
  const menuOpen = !!range && results.length > 0 && !dismissed && !busy && !disabled

  const loadCandidates = useCallback(() => {
    if (!projectId) { setCandidates([]); return }
    // Show the cached list while this is in flight — assets the agent wrote mid-turn show
    // up on the next open without the composer polling.
    api.listAssets(projectId).then(a => setCandidates(flattenCandidates(a))).catch(() => {})
  }, [projectId])

  useEffect(() => { loadCandidates() }, [loadCandidates])
  // Refresh when a query opens (null -> non-null), not on every keystroke.
  const queryActive = range != null
  useEffect(() => { if (queryActive) loadCandidates() }, [queryActive, loadCandidates])
  // A new query starts at the top and clears a previous Escape.
  const queryText = range?.query ?? null
  useEffect(() => { setActive(0); setDismissed(false) }, [queryText])

  // A query that opened and found NOTHING is the signal worth having: the user looked for an
  // asset that is not there. Fires on the query closing, not per keystroke.
  const lastMiss = useRef(null)
  useEffect(() => {
    if (queryText == null) { lastMiss.current = null; return }
    if (results.length || queryText.length < 2 || lastMiss.current === queryText) return
    lastMiss.current = queryText
    track('asset_mention_menu', {
      result_count: '0', query_chars: queryText.length, outcome: 'dismissed', input_method: 'keyboard',
    })
  }, [queryText, results.length])

  // Restore the caret after an insertion (React re-renders from `input`, losing it).
  useEffect(() => {
    if (pendingCaret.current == null) return
    const pos = pendingCaret.current
    pendingCaret.current = null
    taRef.current?.setSelectionRange(pos, pos)
    setCaret(pos)
  }, [input])

  function onComposerChange(e) {
    const text = e.target.value
    setCaret(e.target.selectionStart ?? text.length)
    setInput(text)
    setRefs(r => (r.length ? pruneMentions(r, text) : r))
  }

  function chooseMention(candidate) {
    if (!candidate || !range) return
    // A COUNT and a LENGTH, never the query: what the user typed after `@` is their own
    // filename vocabulary. `query_chars` is one of the three verified scrub-safe *_chars names.
    track('asset_mention_menu', {
      result_count: bucketCount(results.length),
      query_chars: (range.query || '').length,
      outcome: 'selected',
      input_method: 'mouse',
    })
    const out = applyMention(input, range, candidate.path)
    pendingCaret.current = out.caret
    setInput(out.text)
    setDismissed(true)                                  // closed until the next `@`
    setRefs(r => (r.some(m => m.token === out.mention.token) ? r : [...r, out.mention]))
    taRef.current?.focus()
  }

  // Only references whose token is still a whole word in the draft travel with the turn.
  async function submitTurn() {
    const sending = pruneMentions(refs, input)
    // Do NOT drop the sidecar before we know the turn landed. `send` restores the draft on a
    // rejected request; if the references went with it, the retry would post a visible token
    // with nothing structured behind it and the agent would get no resolved path.
    if (!(await send(null, sending))) return
    // Delivered: retire exactly what went out, not everything. Clearing wholesale would also
    // discard anything selected after this turn began.
    const sent = new Set(sending.map(m => m.token))
    setRefs(cur => cur.filter(m => !sent.has(m.token)))
  }

  // Auto-scroll to the newest message, but ONLY if the user hasn't scrolled up to read
  // history. Scrolling up parks them there until they return to the bottom.
  //
  // ALWAYS instant, never smooth. A streaming turn fires this dozens of times, and each new
  // smooth scroll cancels the one still in flight — which is what made the transcript judder
  // for the whole turn. Content arriving is not a gesture the user made, so it gets no motion;
  // the only smooth scroll in this panel is the explicit "Jump to latest" below.
  useEffect(() => {
    if (stickRef.current) endRef.current?.scrollIntoView({ behavior: 'instant', block: 'end' })
  }, [messages, pendingConfirm, pendingQuestion, pendingKeyRequest, pendingCapability, renderingStage])

  function onMessagesScroll() {
    const el = msgsRef.current
    if (!el) return
    const parked = el.scrollHeight - el.scrollTop - el.clientHeight < 80
    stickRef.current = parked
    setAtBottom(parked)
  }

  // The one place a smooth scroll is warranted: the user asked to travel. Keyboard activation
  // lands instantly (Enter/Space on a button is a repeated action; motion would only delay it).
  function jumpToLatest(e) {
    stickRef.current = true
    const smooth = e?.detail > 0   // detail === 0 for keyboard-activated clicks
    endRef.current?.scrollIntoView({ behavior: smooth ? 'smooth' : 'instant', block: 'end' })
  }

  // Grow the composer with its content, up to ~10 lines, then scroll inside it.
  useEffect(() => {
    const el = taRef.current
    if (!el) return
    el.style.height = 'auto'
    el.style.height = Math.min(el.scrollHeight, 220) + 'px'
  }, [input])

  return (
    <section className={`panel chat ${className}`.trim()}>
      <div className="chat-header">
        <h2>Agent</h2>
        <div className="chat-header-actions">
          {threads && threads.length > 0 && (
            <select
              className="thread-select"
              value={activeThread || ''}
              onChange={e => e.target.value && loadThread(e.target.value)}
              disabled={busy}
              title="Chat history"
            >
              <option value="">{activeThread ? 'Switch thread…' : 'History…'}</option>
              {threads.map(t => (
                <option key={t.thread_id} value={t.thread_id}>{t.title}</option>
              ))}
            </select>
          )}
          <button className="new-chat-btn" onClick={newChat} title="New chat" disabled={busy}>＋</button>
        </div>
      </div>
      <div className="messages" ref={msgsRef} onScroll={onMessagesScroll}>
        {messages.length === 0 && (
          <p className="empty">{disabled ? 'Select or create a project to start.' : 'Tell the agent what to make.'}</p>
        )}
        {messages.map((m, i) => <Message key={i} m={m} toolResults={toolResults} showCost={showCost} />)}
        {renderingStage && <RenderProgress />}
        {pendingConfirm && (
          <div className="confirm-card">
            <div className="confirm-title">⚠ Confirm command</div>
            <div className="confirm-reason">{pendingConfirm.reason}</div>
            <pre className="confirm-cmd">{pendingConfirm.input?.command || JSON.stringify(pendingConfirm.input)}</pre>
            <div className="confirm-actions">
              <button className="approve" onClick={() => resolveConfirm(true)}>Allow</button>
              <button className="deny" onClick={() => resolveConfirm(false)}>Block</button>
            </div>
          </div>
        )}
        <div ref={endRef} />
      </div>
      {!atBottom && messages.length > 0 && (
        <button type="button" className="jump-latest" onClick={jumpToLatest}>Jump to latest</button>
      )}
      {pendingQuestion && <QuestionCard q={pendingQuestion} onAnswer={answerQuestion} />}
      {pendingKeyRequest && <ApiKeyCard req={pendingKeyRequest} onProvide={provideKey} onSkip={skipKeyRequest} />}
      {pendingCapability && <CapabilityCard req={pendingCapability} onResolve={resolveCapability} />}
      {auth?.providers && (!selectedProvider?.connected || selectedProvider?.needs_reauth) && onReconnect && (
        <div className="auth-reconnect">
          <span className="auth-reconnect-msg">
            <IconAlert size={14} />
            {selectedProvider?.needs_reauth
              ? 'This AI connection needs attention before the agent can run.'
              : 'Connect an AI provider to use the agent. The editor remains available.'}
          </span>
          <button type="button" className="claude-btn claude-btn-sm" onClick={onReconnect}>
            AI Providers
          </button>
        </div>
      )}
      <form className="composer" onSubmit={e => { e.preventDefault(); submitTurn() }}>
        {menuOpen && (
          <ul className="mention-menu" id="mention-menu" role="listbox" aria-label="Project assets">
            {results.map((c, i) => {
              const Icon = GROUP_ICON[c.group] || IconFolder
              const heading = c.group !== results[i - 1]?.group ? GROUP_LABEL[c.group] : null
              return (
                <li key={c.path} className="mention-row">
                  {/* A run-length heading over the RANKED order — it labels provenance
                      without reordering anything the ranking decided. */}
                  {heading && <div className="mention-group" aria-hidden="true">{heading}</div>}
                  <div
                    id={`mention-opt-${i}`}
                    role="option"
                    aria-selected={i === active}
                    className={`mention-item${i === active ? ' active' : ''}`}
                    // pointer-DOWN, prevented: a blur would close the menu before a click lands.
                    onMouseDown={e => { e.preventDefault(); chooseMention(c) }}
                    onMouseEnter={() => setActive(i)}
                  >
                    <Icon size={14} />
                    <span className="mention-text">
                      <span className="mention-name">{c.name}</span>
                      <span className="mention-path">{c.path}</span>
                    </span>
                  </div>
                </li>
              )
            })}
          </ul>
        )}
        <textarea
          ref={taRef}
          className="composer-input"
          rows={1}
          placeholder={busy ? 'Agent is working…' : 'Message the agent…  (@ to attach an asset, Enter to send)'}
          value={input}
          role="combobox"
          aria-expanded={menuOpen}
          aria-controls="mention-menu"
          aria-autocomplete="list"
          aria-activedescendant={menuOpen ? `mention-opt-${active}` : undefined}
          onChange={onComposerChange}
          onSelect={e => setCaret(e.target.selectionStart ?? 0)}
          onKeyDown={e => {
            // The menu intercepts ONLY while it has results. Shift+Enter falls through to a
            // newline in both states and never selects.
            if (menuOpen) {
              if (e.key === 'ArrowDown') {
                e.preventDefault(); setActive(i => (i + 1) % results.length); return
              }
              if (e.key === 'ArrowUp') {
                e.preventDefault(); setActive(i => (i - 1 + results.length) % results.length); return
              }
              if (e.key === 'Escape') { e.preventDefault(); setDismissed(true); return }
              if (e.key === 'Tab' || (e.key === 'Enter' && !e.shiftKey)) {
                e.preventDefault(); chooseMention(results[active]); return
              }
            }
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault()
              submitTurn()
            }
          }}
          disabled={disabled || busy}
        />
        {busy
          ? <button type="button" className="stop-btn" onClick={stop} title="Stop the agent">■ Stop</button>
          : <button type="submit" className="btn-primary" disabled={disabled || !input.trim()}>Send</button>}
      </form>
      <div className="composer-bar">
        <select
          className="model-select"
          value={provider || ''}
          onChange={e => setProvider?.(e.target.value)}
          title="AI provider"
        >
          {Object.values(auth?.providers || {}).filter(item => item.configured).map(item => (
            <option key={item.id} value={item.id}>{item.label || item.id}</option>
          ))}
          {!Object.values(auth?.providers || {}).some(item => item.configured) && (
            <option value="">Local / no AI</option>
          )}
        </select>
        <select
          className="model-select"
          value={model}
          onChange={e => setModel?.(e.target.value)}
          title="Agent model (applies to your next message)"
        >
          {effectiveModels.map(m => (
            <option key={m.id} value={m.id}>
              {m.label}{m.recommended ? ' · Recommended' : ''}
            </option>
          ))}
        </select>
      </div>
    </section>
  )
}

function RenderProgress() {
  const [pct, setPct] = useState(0)
  useEffect(() => {
    const id = setInterval(() => setPct(p => Math.min(p + 1.5, 90)), 400)
    return () => clearInterval(id)
  }, [])
  return (
    <div className="render-progress">
      <div className="rp-label"><IconMovie size={13} /> Rendering…</div>
      <div className="rp-bar"><div className="rp-fill" style={{ transform: `scaleX(${pct / 100})` }} /></div>
      <div className="rp-pct">{Math.round(pct)}%</div>
    </div>
  )
}

// ─── Question Card (agent asked a clarifying question) ──────────────────────────

function QuestionCard({ q, onAnswer }) {
  const [custom, setCustom] = useState('')
  const send = () => { const v = custom.trim(); if (v) onAnswer(v) }
  return (
    <div className="question-card">
      {q.header && <div className="q-header">{q.header}</div>}
      <div className="q-body md-body" dangerouslySetInnerHTML={{ __html: marked.parse(q.question || '') }} />
      <div className="q-options">
        {(q.options || []).map((opt, i) => (
          <button
            key={i}
            className="q-option"
            onClick={() => onAnswer(opt)}
            dangerouslySetInnerHTML={{ __html: marked.parseInline(opt) }}
          />
        ))}
      </div>
      <div className="q-custom-row">
        <input
          className="q-custom-input"
          type="text"
          placeholder="Or type your own answer…"
          value={custom}
          onChange={e => setCustom(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); send() } }}
        />
        <button type="button" className="q-custom-send" onClick={send} disabled={!custom.trim()}>Send</button>
      </div>
    </div>
  )
}

// ─── API-key Card (agent needs a missing BYOK key) ──────────────────────────────
// A secure, in-chat prompt: the user pastes the key, it's saved to their BYOK .env, and the
// agent's blocked tool is unblocked to retry. "Continue without" declines. The key is masked
// by default (reveal toggle) and posted straight to the local backend — never to the model.

function ApiKeyCard({ req, onProvide, onSkip }) {
  const [value, setValue] = useState('')
  const [reveal, setReveal] = useState(false)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)
  const provider = req.provider || req.label || req.env_var

  async function save() {
    const v = value.trim()
    if (!v || busy) return
    setBusy(true); setErr(null)
    try { await onProvide(v) }
    catch (e) { setErr(String(e.message || e)); setBusy(false) }  // keep the card open to retry
  }
  async function skip() {
    if (busy) return
    setBusy(true)
    try { await onSkip() } finally { setBusy(false) }
  }

  return (
    <div className="apikey-card">
      <div className="ak-header"><IconKey size={14} /> {provider} key needed</div>
      <div className="ak-reason">
        {req.reason
          ? `The agent needs your ${provider} API key ${req.reason}.`
          : `The agent needs your ${provider} API key to continue.`}
        {req.description && <span className="ak-desc"> {req.description}</span>}
      </div>
      <div className="ak-input-row">
        <input
          className="ak-input"
          type={reveal ? 'text' : 'password'}
          placeholder={req.env_var}
          value={value}
          autoFocus
          spellCheck={false}
          autoComplete="off"
          onChange={e => setValue(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); save() } }}
          disabled={busy}
        />
        <button type="button" className="ak-reveal" onClick={() => setReveal(r => !r)}
          title={reveal ? 'Hide' : 'Show'} disabled={busy}>
          {reveal ? <IconEyeOff size={15} /> : <IconEye size={15} />}
        </button>
      </div>
      {err && <div className="ak-err"><IconAlert size={12} /> {err}</div>}
      <div className="ak-actions">
        <button className="ak-save" onClick={save} disabled={busy || !value.trim()}>
          {busy ? 'Saving…' : 'Save & continue'}
        </button>
        <button className="ak-skip" onClick={skip} disabled={busy}>Continue without</button>
      </div>
      <div className="ak-note">Stored locally in your BYOK keys ({req.env_var}) — never sent anywhere but {provider}.</div>
    </div>
  )
}

// ─── Capability Card (agent needs a missing LOCAL pack) ─────────────────────────
// The agent hit a tool whose on-device deps aren't installed. Offer a one-time local install
// (streamed via the shared CapabilityInstall) or "Continue without". On a completed install the
// agent's blocked tool is unblocked to retry; declining tells it to skip that capability.

function CapabilityCard({ req, onResolve }) {
  return (
    <div className="apikey-card">
      <div className="ak-header">Install {req.label || req.pack}?</div>
      <div className="ak-reason">
        The agent needs this on-device capability{req.reason ? ` ${req.reason}` : ' to continue'}.
        {' '}It downloads and installs locally, one time.
      </div>
      <CapabilityInstall
        pack={req.pack}
        label={req.label || req.pack}
        sizeMb={req.size_mb}
        onInstalled={() => onResolve(true)}
      />
      <div className="ak-actions">
        <button className="ak-skip" onClick={() => onResolve(false)}>Continue without</button>
      </div>
      <div className="ak-note">Installed into your local runtime — nothing leaves your Mac.</div>
    </div>
  )
}

// ─── Message ─────────────────────────────────────────────────────────────────

function Message({ m, toolResults, showCost }) {
  if (m.role === 'user') return <div className="msg user">{m.text}</div>
  if (m.role === 'error') return <div className="msg error">⚠ {m.text}</div>
  if (m.role === 'note') return <div className="msg note">{m.text}</div>
  if (m.role === 'result') {
    return (
      <div className="msg result">
        {m.is_error ? '⚠ Turn ended — your next message resumes this session with its context.' : 'Turn complete.'}
        {showCost && m.total_cost_usd != null && <span className="cost"> ${m.total_cost_usd.toFixed(3)}</span>}
        {m.num_turns != null && <span className="muted"> · {m.num_turns} steps</span>}
      </div>
    )
  }
  // assistant / assistant_stream — render items in the ORDER they happened so
  // tool calls and text stay interleaved (text → tool → text → …), not all
  // tool calls hoisted above all text. Consecutive text items are merged so a
  // paragraph split across stream chunks renders as one markdown block.
  const items = m.items || []
  const nodes = []
  let buf = []
  const flush = (key) => {
    if (!buf.length) return
    nodes.push(
      <div key={`t-${key}`} className="md-body"
        dangerouslySetInnerHTML={{ __html: marked.parse(buf.join('')) }} />
    )
    buf = []
  }
  items.forEach((it, i) => {
    if (it.kind === 'text') { buf.push(it.text); return }
    if (it.kind === 'tool_use' || it.kind === 'thinking') {
      flush(i)
      nodes.push(<ActivityChip key={`a-${i}`} item={it} result={it.id ? toolResults?.[it.id] : null} />)
    }
  })
  flush('end')

  return <div className="msg assistant">{nodes}</div>
}

function ActivityChip({ item, result }) {
  const [open, setOpen] = useState(false)
  if (item.kind === 'thinking') return <span className="activity-chip thinking"><IconBrain size={13} /> thinking…</span>

  const Icon = TOOL_ICON[item.name] || IconTool
  const hasResult = result != null
  const resultErr = hasResult && result.is_error
  return (
    <div className={`tool-block ${open ? 'open' : ''}`}>
      <button className={`activity-chip tool clickable ${resultErr ? 'tool-err' : ''}`} onClick={() => setOpen(o => !o)}>
        <span className="tc-caret"><IconChevron size={11} /></span>
        <span className="tc-icon"><Icon size={13} /></span>
        <span className="tc-name">{item.name}</span>
        {item.detail && <span className="tc-detail">{item.detail}</span>}
        {resultErr && <span className="tc-badge err">error</span>}
      </button>
      {open && (
        <div className="tool-expand">
          <div className="te-label">input</div>
          <pre className="te-pre">{formatToolInput(item)}</pre>
          {hasResult && (
            <>
              <div className={`te-label ${resultErr ? 'err' : ''}`}>{resultErr ? 'error' : 'output'}</div>
              <pre className={`te-pre ${resultErr ? 'err' : ''}`}>
                {typeof result.content === 'string' ? result.content : JSON.stringify(result.content, null, 2)}
              </pre>
            </>
          )}
          {!hasResult && <div className="te-pending">awaiting result…</div>}
        </div>
      )}
    </div>
  )
}
