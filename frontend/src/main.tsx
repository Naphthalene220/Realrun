import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, Check, CircleAlert, LoaderCircle, MapPin, MapPinned, Settings2, Smartphone, Terminal, X } from 'lucide-react'
import type { Action, Snapshot } from './api'
import { PauseControl, PhoneControls, StopControl } from './Controls'
import { AppLibrary, Preferences } from './DevicePages'
import { PointLocation } from './PointLocation'
import { useConsole } from './useConsole'
import { Workbench } from './Workbench'
import './style.css'

const standalone = new URLSearchParams(location.search).get('view') === 'map'
const pages = [
  { key: 'workbench', label: '工作台', icon: MapPinned },
  { key: 'point', label: '定点定位', icon: MapPin },
  { key: 'apps', label: '应用', icon: Smartphone },
  { key: 'settings', label: '设置', icon: Settings2 },
] as const
type Page = typeof pages[number]['key']
const phoneActions = new Set(['open_app', 'update_app', 'install_apk', 'prepare_app', 'phone_show', 'restart_phone'])

function Logs({ lines, close }: { lines: Snapshot['logs']; close: () => void }) {
  const output = useRef<HTMLPreElement>(null)
  const follow = useRef(true)
  useEffect(() => {
    const log = output.current
    if (follow.current && log) log.scrollTop = log.scrollHeight
  }, [lines])
  return <section className="log-drawer" aria-label="运行日志">
    <div><strong>运行日志</strong><button className="icon-button" aria-label="关闭日志" onClick={close}><X size={16} /></button></div>
    <pre ref={output} onScroll={event => {
      const { scrollHeight, clientHeight, scrollTop } = event.currentTarget
      follow.current = scrollHeight - clientHeight - scrollTop < 20
    }}>{lines.map(line => line.time + '  ' + line.text).join('\n') || '尚无运行记录'}</pre>
  </section>
}

function App() {
  const [page, setPage] = useState<Page>('workbench')
  const [visitedMap, setVisitedMap] = useState(false)
  const [showLogs, setShowLogs] = useState(false)
  const [dismissed, setDismissed] = useState('')
  const { snapshot, settings, points, logs, connected, error, setError, sending, saved, edit, action: send } = useConsole()
  useEffect(() => {
    function escape(event: KeyboardEvent) {
      if (event.key === 'Escape') setShowLogs(false)
    }
    document.addEventListener('keydown', escape)
    return () => document.removeEventListener('keydown', escape)
  }, [])

  const androidEnabled = settings?.android_enabled === 'yes'
  useEffect(() => {
    if (!androidEnabled && page === 'apps') setPage('workbench')
  }, [androidEnabled, page])
  if (!snapshot || !settings) return <div className="loading" role="status"><img src="/realrun.svg" width="32" alt="" />正在连接本机工作台…</div>
  const { run, point, task } = snapshot
  const action: Action = async (name, values) => {
    const needsAndroid = phoneActions.has(name) || name === 'check' && values?.backend === 'android' ||
      settings.backend === 'android' && ['check', 'run', 'point_start'].includes(name)
    if (needsAndroid && !snapshot.android.ready && !snapshot.busy && page !== 'settings') {
      select('settings')
      return false
    }
    return send(name, values)
  }
  const props = { snapshot, settings, edit, action, disabled: sending || !connected }
  const activeRun = snapshot.busy && task.action === 'run'
  const activePoint = snapshot.busy && task.action === 'point_start'
  const differentDevice = settings.backend !== snapshot.settings.backend
  const stale = activeRun && run.status === 'running' && !!run.lastFixAt && Date.now() / 1000 - run.lastFixAt > 3
  const ready = !differentDevice && snapshot.device.status === 'ready'
  const paused = activeRun && run.status === 'paused'
  const login = snapshot.login
  const status = !connected ? '连接中断' : stale ? '位置更新中断' : snapshot.stopping ? '正在停止' : login ? '等待确认登录' :
    paused ? '已暂停' : activePoint && point.status === 'active' ? '定点定位中' :
    activeRun && run.status === 'running' ? '正在定位' : snapshot.busy ? '正在准备' :
    task.status === 'error' && !differentDevice ? '操作失败' : ready ? '设备已就绪' :
    settings.backend === 'android' ? '待连接虚拟手机' : '待连接 iPhone'
  const issue = (!differentDevice && task.status === 'error' ? task.label : snapshot.phone.error) || ''
  const issueId = snapshot.logCursor + ':' + issue
  const warning = error || (issueId !== dismissed ? issue : '')
  const offPage = snapshot.busy && !(activeRun && page === 'workbench') && !(activePoint && page === 'point')
  const alert = !connected || stale || !!warning
  const select = (key: Page) => {
    if (key === 'point') setVisitedMap(true)
    setPage(key)
    setShowLogs(false)
  }
  return <div className={'app-shell' + (standalone ? ' map-only' : '')}
    data-connected={connected} data-point-count={run.pointCount} data-run-id={run.id}
    data-live={connected && !stale && !paused && !snapshot.stopping && (activeRun && run.status === 'running' || activePoint && point.status === 'active')}>
    {!standalone && <header className="app-header">
      <div className="brand"><img src="/realrun.svg" width="31" height="31" alt="" /><strong>RealRun</strong><span>v{snapshot.version}</span></div>
      <nav aria-label="主导航">
        {pages.filter(item => androidEnabled || item.key !== 'apps').map(({ key, label, icon: Icon }) => <button key={key}
          aria-current={key === page ? 'page' : undefined} onClick={() => select(key)}><Icon size={16} />{label}</button>)}
      </nav>
      <div className="header-state" role="status">
        <i className={'status-dot ' + (alert ? 'warning' : login || paused || snapshot.busy && !ready ? 'pending' : ready || snapshot.busy ? 'ready' : '')} />
        {status}
      </div>
    </header>}
    {snapshot.busy && snapshot.transfer && !standalone && <div className="download-status" role="status">
      <span>{snapshot.transfer.label}</span>
      <progress max={snapshot.transfer.total || 1} value={snapshot.transfer.total ? snapshot.transfer.done : undefined}
        aria-label={snapshot.transfer.label} />
      <span>{snapshot.transfer.total ? Math.floor(100 * snapshot.transfer.done / snapshot.transfer.total) + '%' :
        (snapshot.transfer.done / 1e6).toFixed(1) + ' MB'}</span>
    </div>}
    {warning && <div className="error-banner" role="alert">
      <CircleAlert size={17} /><span>{warning}</span>
      <button className="icon-button" aria-label="关闭提示" onClick={() => {
        if (error) setError('')
        else setDismissed(issueId)
      }}><X size={16} /></button>
    </div>}
    {(!connected || stale) && <div className="connection-banner" role="status">
      {stale ? '超过 3 秒没有收到新位置，轨迹停留在最后一个已确认的坐标。' : '与本机服务的连接已中断，正在重连。当前显示上次收到的位置。'}
    </div>}
    {!standalone && login && !snapshot.stopping && <div className="activity-bar login-prompt" role="status">
      <Smartphone size={18} /><span>{login.message}</span>
      {snapshot.phone.status !== 'open' && snapshot.capabilities?.nativeWindows && <PhoneControls {...props} />}
      <button className="button primary" disabled={props.disabled || login.checking}
        onClick={() => action('confirm_login', {app: login.app})}>
        <Check size={15} />{login.checking ? '正在检查' : '登录完成，继续'}
      </button>
    </div>}
    {!standalone && offPage && <div className="activity-bar">
      {paused ? <Activity size={16} /> : <LoaderCircle size={16} className="spin" />}
      <span title={task.label}>{login ? '等待确认后开始定位' : activeRun ? paused ? '路线已暂停' : '路线定位中' : activePoint ? '定点定位中' : task.label}</span>
      {activeRun && <PauseControl {...props} />}
      <StopControl {...props} />
    </div>}
    {page === 'workbench' && <Workbench {...props} points={points} standalone={standalone} onSettings={() => select('settings')} />}
    {visitedMap && <div className="point-container" hidden={page !== 'point'}>
      <PointLocation backend={settings.backend} app={settings.app} snapshot={snapshot} disabled={props.disabled}
        onBackend={backend => edit('backend', backend)} onAction={action} />
    </div>}
    {page === 'apps' && androidEnabled && <AppLibrary {...props} onSettings={() => select('settings')} />}
    {page === 'settings' && <Preferences {...props} saved={saved} />}
    {!standalone && <footer className="status-footer">
      <div className="task-status" title={task.label}>
        {snapshot.busy && !paused ? <LoaderCircle size={14} className="spin" /> :
          task.status === 'success' ? <Check size={14} /> : <Activity size={14} />}
        <span>{differentDevice ? '下次操作将使用所选设备' : task.label}</span>
      </div>
      <span className="status-device">{ready ? snapshot.device.serial || snapshot.device.label :
        settings.backend === 'android' ? settings.avd || snapshot.android.avd : 'iPhone / iPad'}</span>
      <button className="quiet-button" aria-expanded={showLogs} onClick={() => setShowLogs(!showLogs)}>
        <Terminal size={14} />{showLogs ? '收起日志' : '运行日志'}
      </button>
    </footer>}
    {showLogs && <Logs lines={logs} close={() => setShowLogs(false)} />}
  </div>
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>)
