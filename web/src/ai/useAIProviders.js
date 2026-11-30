import { useCallback, useEffect, useRef, useState } from 'react'

import * as api from '../api.js'

const POLL_MS = 20000

export function useAIProviders() {
  const [status, setStatus] = useState(null)
  const [loading, setLoading] = useState(true)
  const alive = useRef(true)

  const refresh = useCallback(() => api.getAIProviders()
    .then(value => {
      if (alive.current) setStatus(value)
      return value
    })
    .catch(() => null)
    .finally(() => {
      if (alive.current) setLoading(false)
    }), [])

  useEffect(() => {
    alive.current = true
    refresh()
    const timer = setInterval(refresh, POLL_MS)
    const focus = () => refresh()
    window.addEventListener('focus', focus)
    return () => {
      alive.current = false
      clearInterval(timer)
      window.removeEventListener('focus', focus)
    }
  }, [refresh])

  return { status, loading, refresh }
}
