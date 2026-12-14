import { useState } from 'react'
import { Check, LoaderCircle, Pause, Play, Power, RefreshCw, Smartphone, Square } from 'lucide-react'
import type { Action, Edit, Settings, Snapshot } from './api'

export type PanelProps = {
  snapshot: Snapshot
  settings: Settings
  edit: Edit
  action: Action
  disabled: boolean
}

export const apps = {
  tyys: { name: '浙大体艺', hint: '按应用提示完成权限设置和统一身份认证。' },
  ding: { name: '钉钉', hint: '在钉钉内登录后，进入所在组织的小程序。' },
}

export function timeLabel(seconds: number) {
  const value = Math.floor(seconds * 10)
  return String(Math.floor(value / 600)).padStart(2, '0') + ':' +
    String(Math.floor(value / 10) % 60).padStart(2, '0') + '.' + value % 10
}

export function paceLabel(speed: number) {
  if (!Number.isFinite(speed) || speed < .1) return '—'
  const seconds = Math.round(1000 / speed)
  return Math.floor(seconds / 60) + '′' + String(seconds % 60).padStart(2, '0') + '″'
}

export function BackendSwitch({ settings, edit, disabled, snapshot, onSettings }: PanelProps & { onSettings: () => void }) {
  if (settings.android_enabled !== 'yes') return <div className="ios-device">
    <strong><Smartphone size={18} />iPhone / iPad</strong>
    <button className="text-button" onClick={onSettings}>启用 Android</button>
  </div>
  return <div className="segmented" role="group" aria-label="设备类型">
    {(['android', 'ios'] as const).map(backend => <button key={backend}
      type="button" disabled={snapshot.busy || snapshot.phoneBusy || disabled} aria-pressed={settings.backend === backend}
      className={settings.backend === backend ? 'active' : ''} onClick={() => edit('backend', backend)}>
      {backend === 'ios' ? 'iPhone' : 'Android'}
    </button>)}
  </div>
}

export function PhoneControls({ snapshot, action, disabled, power = false }: {
  snapshot: Snapshot; action: Action; disabled: boolean; power?: boolean
}) {
  const [confirmOff, setConfirmOff] = useState(false)
  const open = snapshot.phone.status === 'open'
  const activeSession = snapshot.settings.backend === 'android' && ['point_start', 'run'].includes(snapshot.task.action)
  const blocked = disabled || snapshot.phoneBusy || snapshot.stopping ||
    (snapshot.busy && (!activeSession || snapshot.device.status !== 'ready'))
  return <div className="phone-controls">
    <button className="button" disabled={blocked} onClick={() => action(open ? 'phone_hide' : 'phone_show')}>
      {snapshot.phoneBusy ? <LoaderCircle size={15} className="spin" /> : <Smartphone size={15} />}
      {open ? '收起手机' : '显示手机'}
    </button>
    {(open || snapshot.phone.status === 'error') &&
      <button className="icon-button" disabled={blocked} title="画面卡住或黑屏时重新连接窗口"
        aria-label="重连手机窗口" onClick={() => action('phone_reconnect')}><RefreshCw size={15} /></button>}
    {power && snapshot.device.status !== 'off' && !confirmOff &&
      <button className="button" disabled={disabled || snapshot.busy || snapshot.phoneBusy}
        onClick={() => setConfirmOff(true)}><Power size={15} />关闭虚拟手机</button>}
    {power && confirmOff && <div className="power-confirm">
      <span>关闭后释放电脑资源，保留已安装应用。</span>
      <button className="button" onClick={() => setConfirmOff(false)}>取消</button>
      <button className="button danger" disabled={disabled || snapshot.busy} onClick={() => {
        setConfirmOff(false)
        void action('shutdown_phone')
      }}><Check size={15} />确认关机</button>
    </div>}
  </div>
}

export function StopControl({ snapshot, action }: { snapshot: Snapshot; action: Action }) {
  const position = ['run', 'point_start'].includes(snapshot.task.action)
  return <button className="button danger" disabled={snapshot.stopping} onClick={() => action('stop')}>
    {snapshot.stopping ? <LoaderCircle className="spin" size={15} /> : <Square size={14} />}
    {snapshot.stopping ? '正在停止' : position ? '停止定位' : '取消任务'}
  </button>
}

export function PauseControl({ snapshot, action, disabled }: { snapshot: Snapshot; action: Action; disabled: boolean }) {
  const paused = snapshot.run.status === 'paused'
  if (snapshot.stopping || (!paused && snapshot.run.status !== 'running')) return null
  return <button className="button" disabled={disabled} onClick={() => action(paused ? 'resume' : 'pause')}>
    {paused ? <Play size={15} /> : <Pause size={15} />}{paused ? '继续' : '暂停'}
  </button>
}
