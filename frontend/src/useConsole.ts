import { useCallback, useEffect, useRef, useState } from 'react'
import { api, type Action, type Edit, type Fix, type Settings, type Snapshot } from './api'

const immediateActions = new Set(['stop', 'pause', 'resume', 'point_move', 'phone_hide', 'map_window', 'save_place', 'remove_place'])

export function useConsole() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [draft, setDraft] = useState<Partial<Settings>>({})
  const [points, setPoints] = useState<Fix[]>([])
  const [logs, setLogs] = useState<Snapshot['logs']>([])
  const [connected, setConnected] = useState(false)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(0)
  const [saved, setSaved] = useState(false)
  const cursor = useRef({ run: '', points: 0, logs: 0 })
  const timer = useRef<number | undefined>(undefined)
  const requestId = useRef(0)
  const running = useRef(false)

  const refresh = useCallback(async function poll() {
    window.clearTimeout(timer.current)
    const id = ++requestId.current
    let delay = 1200
    try {
      const current = cursor.current
      const next = await api.state(current.points, current.run, current.logs)
      if (!running.current || id !== requestId.current) return
      setSnapshot(next)
      setConnected(true)
      if (next.run.reset) {
        setPoints(next.run.points)
      } else if (next.run.points.length) {
        setPoints(previous => {
          const all = previous.concat(next.run.points)
          if (all.length <= 12000) return all
          return all.filter((_, index) => index % 2 === 0 || index === all.length - 1)
        })
      }
      if (next.logs.length) setLogs(previous => previous.concat(next.logs).slice(-300))
      cursor.current = { points: next.run.cursor, run: next.run.id, logs: next.logCursor }
      delay = next.busy || next.phoneBusy ? 350 : 1800
    } catch {
      if (id === requestId.current) setConnected(false)
    } finally {
      if (running.current && id === requestId.current) timer.current = window.setTimeout(poll, delay)
    }
  }, [])

  useEffect(() => {
    running.current = true
    void refresh()
    return () => {
      running.current = false
      requestId.current++
      window.clearTimeout(timer.current)
    }
  }, [refresh])

  const edit: Edit = (key, value) => {
    setSaved(false)
    setDraft(previous => ({ ...previous, [key]: value }))
  }

  const action: Action = async (name, values = {}) => {
    setError('')
    setPending(count => count + 1)
    try {
      if (name === 'toggle_android') {
        const enabled = values.enabled === true
        const stored = await api.save({android_enabled: enabled ? 'yes' : 'no', backend: enabled ? 'android' : 'ios'})
        setSnapshot(current => current && ({ ...current, settings: stored.settings }))
        setDraft(previous => {
          const next = { ...previous }
          delete next.backend
          return next
        })
        await refresh()
        return true
      }
      if (!immediateActions.has(name) && !snapshot?.busy) {
        const changes = { ...draft }
        if (snapshot?.settings.android_enabled === 'no') {
          for (const key of ['sdk', 'serial', 'avd', 'android_home', 'android_gpu', 'android_quality',
               'scrcpy', 'app', 'launch_app'] as const) delete changes[key]
        }
        if (name !== 'run' && name !== 'save') {
          for (const key of ['speed', 'distance_km', 'minutes', 'profile', 'route'] as const) delete changes[key]
        }
        if (['open_app', 'update_app', 'install_apk', 'setup_android', 'prepare_phone', 'restart_phone', 'phone_show',
             'phone_reconnect', 'shutdown_phone', 'confirm_login'].includes(name)) {
          changes.backend = 'android'
          if (typeof values.app === 'string' && ['open_app', 'update_app'].includes(name)) {
            changes.app = values.app
            changes.launch_app = 'yes'
          }
        }
        if (name === 'check' && values.backend === 'android') changes.backend = 'android'
        if (name === 'mount' || name === 'clear_location') changes.backend = 'ios'
        if (Object.keys(changes).length || name === 'save') {
          const stored = await api.save(changes)
          setSnapshot(current => current && ({ ...current, settings: stored.settings }))
          setDraft(previous => Object.fromEntries(Object.entries(previous).filter(([key, value]) =>
            !(key in changes) || draft[key as keyof Settings] !== value)))
          setSaved(name === 'save')
        }
      }
      if (name !== 'save') await api.action(name, values)
      await refresh()
      return true
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : '操作失败，请重试。')
      return false
    } finally {
      setPending(count => count - 1)
    }
  }

  const settings = snapshot && { ...snapshot.settings, ...draft }
  if (settings?.android_enabled === 'no') settings.backend = 'ios'
  return { snapshot, settings, points, logs, connected, error, setError, sending: pending > 0, saved, edit, action }
}
