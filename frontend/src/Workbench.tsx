import { useState } from 'react'
import { ArrowUpRight, ClipboardCheck, Clock3, Flag, Gauge, LocateFixed, Play, Route, Timer } from 'lucide-react'
import type { Fix, Settings } from './api'
import { apps, BackendSwitch, paceLabel, PauseControl, PhoneControls, StopControl, timeLabel, type PanelProps } from './Controls'
import { MapView } from './MapView'

const routes = {
  'ZJGroute.txt': '紫金港 · 东田径场',
  'ZJGWestTrack.geojson': '紫金港 · 西田径场（400 米）',
  'YQroute.txt': '玉泉 · 默认路线',
  'HNroute.txt': '海宁 · 默认路线',
}
const noPoints: Fix[] = []

function GoalRing({ progress }: {progress: number}) {
  const percent = Math.min(100, Math.max(0, 100 * progress || 0))
  const text = Math.floor(percent) + '%'
  return <div className="goal-ring" title={'目标进度 ' + text} aria-hidden>
    <svg viewBox="0 0 50 50" width="48" height="48">
      <circle cx="25" cy="25" r="21" />
      <circle cx="25" cy="25" r="21" pathLength="100" strokeDasharray="100"
        strokeDashoffset={100 - percent} transform="rotate(-90 25 25)" />
    </svg>
    {percent > 0 ? <span>{percent < 1 ? '<1%' : text}</span> : <Flag size={18} />}
  </div>
}

function SpeedTrace({ points }: { points: Fix[] }) {
  const last = points.at(-1)
  if (!last || last.elapsed < 2) return null
  const start = Math.max(0, last.elapsed - 30)
  const samples = points.slice(-200).filter(p => p.elapsed >= start)
  if (samples.length < 2) return null
  const max = Math.max(...samples.map(p => p.speed))
  if (!(max > 0)) return null
  const trace = samples.map(p => [
    112 * (p.elapsed - start) / (last.elapsed - start), 19 - 17 * p.speed / max,
  ].join(',')).join(' ')
  const title = '近 ' + Math.floor(last.elapsed - start) + ' 秒速度变化，峰值 ' + max.toFixed(2) + ' m/s'
  return <span className="speed-trace" title={title}>
    <svg viewBox="0 0 112 20" width="112" height="20" role="img" aria-label={title}>
      <polyline points={trace} strokeWidth="1.65" stroke="currentColor" fill="none" />
    </svg>速度趋势
  </span>
}

function limitMessage(settings: Settings) {
  const distance = Number(settings.distance_km)
  const minutes = Number(settings.minutes)
  const speed = Number(settings.speed)
  if (!Number.isFinite(speed) || speed < .1 || speed > 100) return '速度范围为 0.1–100 m/s'
  if (!settings.distance_km.trim() || !Number.isFinite(distance) || distance < 0 || (distance > 0 && distance < .001))
    return '里程至少 0.001 公里，填 0 取消限制'
  if (!/^\d+$/.test(settings.minutes) || !Number.isSafeInteger(minutes)) return '时长请填非负整数'
  return distance || minutes ? '' : '里程和时长至少填写一项'
}

function paceText(speed: string) {
  const label = paceLabel(Number(speed))
  return label === '—' ? '' : label.replace('′', ':').replace('″', '')
}

function fromPace(value: string) {
  const match = /^(\d{1,3})[:：]([0-5]\d)$/.exec(value.trim())
  if (!match) return null
  const speed = 1000 / (Number(match[1]) * 60 + Number(match[2]))
  if (speed > 100 || speed < .1) return null
  return String(Number(speed.toFixed(7)))
}

function Parameters(props: PanelProps & { onSettings: () => void }) {
  const { snapshot, settings, edit, action, disabled, onSettings } = props
  const [pace, setPace] = useState<string | null>(null)
  const android = settings.backend === 'android'
  const locked = disabled || snapshot.busy || snapshot.phoneBusy
  const active = snapshot.busy && ['run', 'point_start'].includes(snapshot.task.action)
  const selected = settings.app === 'ding' ? 'ding' : 'tyys'
  const app = apps[selected]
  const invalid = limitMessage(settings)
  const appReady = snapshot.apps[selected].installed
  const withApp = settings.launch_app === 'yes'
  const confirmed = !!snapshot.apps[selected].confirmedAt
  return <aside className="run-sidebar" aria-label="定位设置">
    <section className="device-area">
      <BackendSwitch {...props} />
      {android ? <>
        <div className="quick-app">
          <select id="work-app" aria-label="当前应用" disabled={locked} value={withApp ? selected : 'none'}
            onChange={event => {
              edit('launch_app', event.target.value === 'none' ? 'no' : 'yes')
              if (event.target.value !== 'none') edit('app', event.target.value)
            }}>
            {Object.entries(apps).map(([key, item]) => <option key={key} value={key}>{item.name}</option>)}
            <option value="none">仅定位，不打开应用</option>
          </select>
          {withApp && snapshot.android.ready && <button className="button" data-testid="quick-open" aria-label={'打开' + app.name}
            disabled={!!snapshot.login || locked && !(active && snapshot.device.status === 'ready' && !snapshot.stopping && !snapshot.phoneBusy && !disabled)}
            onClick={() => action('open_app', {app: selected})}>
            {appReady === false && !active ? '安装并打开' : '打开'}<ArrowUpRight size={15} />
          </button>}
        </div>
        {!snapshot.android.ready
          ? <button className="text-button setup-link" disabled={locked} onClick={onSettings}>查看 Android 环境设置 <ArrowUpRight size={13} /></button>
          : <span className="field-hint">{!withApp ? '虚拟手机自动连接，无需接线。' : confirmed
            ? '开始时打开' + app.name + '，沿用上次登录。' : appReady
              ? '已安装 ' + snapshot.apps[selected].version + '，首次使用需确认登录。'
              : '首次启动自动安装并打开应用，登录后继续。'}</span>}
      </> : <span className="field-hint">USB 连接并解锁，开始时自动挂载镜像。</span>}
      {(!android || snapshot.android.ready) && <div className="device-actions">
        <button className="button" disabled={locked} onClick={() => action('check')}><ClipboardCheck size={15} />检查设备</button>
        {android ? <PhoneControls snapshot={snapshot} action={action} disabled={disabled} /> :
          <button className="button" disabled={locked} onClick={() => action('clear_location')}><LocateFixed size={15} />恢复真实定位</button>}
      </div>}
    </section>
    <section className="route-settings">
      <div className="field">
        <label htmlFor="work-route">路线</label>
        <select id="work-route" disabled={locked} value={settings.route} onChange={event => edit('route', event.target.value)}>
          {Object.entries(routes).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
      </div>
      <div className="paired-fields">
        <div className="field">
          <label htmlFor="work-pace">目标配速 <span>/km</span></label>
          <input id="work-pace" disabled={locked} value={pace ?? paceText(settings.speed)} placeholder="5:00"
            maxLength={6} aria-invalid={pace !== null && !fromPace(pace)}
            onChange={event => {
              setPace(event.target.value)
              edit('speed', fromPace(event.target.value) ?? '')
            }} onBlur={() => { if (pace && fromPace(pace)) setPace(null) }} />
        </div>
        <div className="field">
          <label htmlFor="work-speed">速度 <span>m/s</span></label>
          <input id="work-speed" disabled={locked} type="number" min="0.1" max="100" step="any"
            value={settings.speed} onChange={event => { setPace(null); edit('speed', event.target.value) }} />
        </div>
      </div>
      <span className="field-hint pace-preview" data-testid="target-pace">
        {pace !== null && !fromPace(pace) ? '配速格式为 分:秒，如 5:00' :
          paceLabel(Number(settings.speed)) + '/km · ' + (Number(settings.speed) * 3.6).toFixed(2) + ' km/h'}
      </span>
      <div className="paired-fields">
        <div className="field">
          <label htmlFor="work-distance">目标里程 <span>km</span></label>
          <input id="work-distance" disabled={locked} type="number" min="0" step="any"
            value={settings.distance_km} onChange={event => edit('distance_km', event.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="work-minutes">时长上限 <span>分钟</span></label>
          <input id="work-minutes" disabled={locked} type="number" min="0" step="1"
            value={settings.minutes} onChange={event => edit('minutes', event.target.value)} />
        </div>
      </div>
      <span className={invalid ? 'field-hint invalid' : 'field-hint'} role={invalid ? 'alert' : undefined}>
        {invalid || (Number(settings.distance_km) && Number(settings.minutes) ? '先达到任一目标即停止，填 0 取消单项限制。' :
          Number(settings.minutes) ? '仅按时长停止' : '仅按里程停止')}
      </span>
      <div className="field">
        <label htmlFor="work-profile">配速波动</label>
        <select id="work-profile" disabled={locked} value={settings.profile} onChange={event => edit('profile', event.target.value)}>
          <option value="constant">匀速</option><option value="steady">平稳</option>
          <option value="recreational">业余跑者</option><option value="variable">波动较大</option>
        </select>
      </div>
    </section>
  </aside>
}

type Props = PanelProps & { points: Fix[]; standalone: boolean; onSettings: () => void }

export function Workbench(props: Props) {
  const {snapshot, settings, points, standalone, disabled, action} = props
  const running = snapshot.busy && snapshot.task.action === 'run'
  const android = settings.backend === 'android'
  const linked = android && settings.launch_app === 'yes'
  const run = snapshot.run
  const route = running && run.route ? run.route : settings.route
  const current = run.route === route && run.backend === settings.backend
  const last = current ? points.at(-1) : undefined
  const distance = current ? run.distance : 0
  const elapsed = current ? run.elapsed : 0
  const speed = current ? run.speed : 0
  const targetKm = last && run.distanceKm != null ? run.distanceKm : Number(settings.distance_km)
  const targetMinutes = last && run.minutes != null ? run.minutes : Number(settings.minutes)
  const distanceLimit = targetKm * 1000
  const timeLimit = targetMinutes * 60
  const progress = current && ['completed', 'duration'].includes(run.reason) ? 1 :
    Math.max(distanceLimit ? distance / distanceLimit : 0, timeLimit ? elapsed / timeLimit : 0)
  const estimate = Math.min(Number(settings.distance_km) * 1000 / Number(settings.speed) || Infinity, Number(settings.minutes) * 60 || Infinity)
  const valid = !limitMessage(settings)
  const paused = run.status === 'paused'
  const message = paused ? '已暂停，计时和里程已冻结' : snapshot.login ? '等待登录，尚未发送位置' :
    running && run.status === 'starting' ? '正在准备定位' : running ? '按设备确认的位置更新' :
    last ? ({ completed: '已达到目标里程', duration: '已达到时长上限', stopped: '已停止定位' } as Record<string, string>)[run.reason] || '轨迹已保留' : ''
  const routeLabel = android ? '路线工作台' : 'iPhone 路线工作台'
  return <div className="workspace">
    {!standalone && <Parameters {...props} />}
    <main className="work-main">
      <div className="work-heading">
        <div className="work-title"><GoalRing progress={progress} /><div><h1>{standalone ? '实时轨迹' : routeLabel}</h1>
          <p>{!running && last ? '上次' + message + ' · ' : ''}{running ? message : valid ? '按目标配速预计 ' + timeLabel(estimate).split('.')[0] : '请检查路线设置'}</p>
        </div></div>
        {!standalone && <div className="run-controls">
          {running ? <>
            <PauseControl snapshot={snapshot} disabled={disabled} action={action} />
            <StopControl snapshot={snapshot} action={action} />
          </> : android && !snapshot.android.ready ?
            <button className="button primary" data-testid="start-run" onClick={props.onSettings}><ArrowUpRight size={16} />准备 Android</button> :
            <button className="button primary" data-testid="start-run"
            disabled={!valid || disabled || snapshot.busy || snapshot.phoneBusy}
            onClick={() => action('run', linked ? {app: settings.app} : {})}>
            <Play size={16} />{linked ? '打开应用并开始' : '开始定位'}</button>}
        </div>}
      </div>
      <div className="run-metrics">
        <div><span><Route size={15} />已行进</span>
          <strong data-testid="run-distance" data-metres={distance}>{distance < 1000 ? distance.toFixed(1) : (distance / 1000).toFixed(3)}<small>{distance < 1000 ? 'm' : 'km'}</small></strong>
          <em>{distanceLimit > 0 ? '目标 ' + targetKm + ' km' : '不限里程'}</em></div>
        <div><span><Gauge size={15} />即时配速</span>
          <strong data-testid="instant-pace" data-speed={speed}>{paceLabel(speed)}<small>/km</small></strong>
          <em data-testid="instant-speed">{speed.toFixed(2)} m/s</em></div>
        <div><span><Clock3 size={15} />用时</span>
          <strong data-testid="run-elapsed" data-seconds={elapsed}>{timeLabel(elapsed)}</strong>
          <em>{timeLimit > 0 ? '上限 ' + targetMinutes + ' 分钟' : '不限时长'}</em></div>
        <div><span><Timer size={15} />平均配速</span>
          <strong data-testid="average-pace">{paceLabel(elapsed > 0 ? distance / elapsed : 0)}<small>/km</small></strong>
          <em>{elapsed > 0 ? (distance / elapsed * 3.6).toFixed(2) + ' km/h' : '等待起步'}</em></div>
      </div>
      <progress className="route-progress" aria-label="路线完成进度" max={1} value={Math.min(1, progress || 0)} />
      <MapView route={route} points={current ? points : noPoints} standalone={standalone} onWindow={() => action('map_window')} />
      <div className="run-detail">
        <span>{last ? last.latitude.toFixed(6) + ', ' + last.longitude.toFixed(6) : '等待第一个位置'}</span>
        {current && <SpeedTrace points={points} />}
        <span data-testid="fix-count">{current ? run.pointCount : 0} 次位置更新</span>
      </div>
    </main>
  </div>
}
