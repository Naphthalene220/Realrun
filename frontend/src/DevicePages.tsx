import { useState } from 'react'
import {
  ArrowDownToLine, ArrowUpRight, Check, CheckCheck, Download, HardDrive, Laptop, RefreshCw, Settings2, ShieldCheck, Smartphone
} from 'lucide-react'
import { apps, PhoneControls, type PanelProps } from './Controls'

export function AppLibrary(props: PanelProps & { onSettings: () => void }) {
  const { settings, snapshot, disabled, action } = props
  const locked = snapshot.busy || disabled || snapshot.phoneBusy
  if (!snapshot.android.ready) return <main className="page-content"><div className="page-inner">
    <div className="page-heading">
      <div><h1>应用与登录</h1><p>准备 Android 环境后，即可安装浙大体艺、钉钉或本机 APK。</p></div>
      <button className="button primary" onClick={props.onSettings}><Download size={15} />准备 Android</button>
    </div>
    <p className="inline-note">{snapshot.android.hint}</p>
  </div></main>
  const canOpen = !disabled && !snapshot.phoneBusy && !snapshot.stopping && !snapshot.login &&
    (!snapshot.busy || (settings.backend === 'android' && snapshot.device.status === 'ready' &&
      ['run', 'point_start'].includes(snapshot.task.action)))
  return <main className="page-content">
    <div className="page-inner">
      <div className="page-heading">
        <div><h1>应用与登录</h1>
          <p>首次打开会自动准备虚拟手机并安装应用。后续可直接在工作台启动。</p>
        </div>
        <button className="button" disabled={locked} onClick={() => action('check', { backend: 'android' })}>
          <RefreshCw size={15} />刷新应用</button>
      </div>
      <div className="device-row">
        <div><Smartphone size={18} /><span>{settings.avd || snapshot.android.avd}</span></div>
        <PhoneControls {...props} power />
      </div>
      {settings.backend !== 'android' && <p className="inline-note">使用此页的应用功能会切换到 Android 虚拟手机。</p>}
      {Object.entries(apps).map(([key, app]) => {
        const info = snapshot.apps[key]
        const confirmed = !!info.confirmedAt
        return <section className="app-entry" key={key}>
          <div className={'app-avatar ' + key} aria-hidden>{key === 'tyys' ? '体艺' : '钉钉'}</div>
          <div className="app-info">
            <h2>{app.name}</h2>
            <div className="app-metadata">
              {info.installed === null ? '未检查安装状态' : info.installed ? '已安装' + (info.version ? ' · ' + info.version : '') : '未安装'}
              <span>{confirmed ? '已确认登录' : '尚未确认登录'}</span>
            </div>
            <p>{confirmed ? '继续使用虚拟手机中保存的会话。若应用要求验证，请重新登录。' : app.hint}</p>
            <div className="app-inline-actions">
              <button className="text-button" disabled={locked || (!confirmed && info.installed !== true)}
                onClick={() => action('confirm_login', {app: key, confirmed: !confirmed})}>
                <CheckCheck size={15} />{confirmed ? '清除登录标记' : '我已完成登录'}
              </button>
              <button className="text-button" disabled={locked} onClick={() => action('update_app', {app: key})}>
                <ArrowDownToLine size={15} />安装官方最新版</button>
            </div>
          </div>
          <button className="button primary" aria-label={'打开' + app.name} disabled={!canOpen || (snapshot.busy && info.installed === false)}
            onClick={() => action('open_app', {app: key})}>
            {info.installed === false ? '安装并打开' : confirmed ? '打开应用' : '打开并登录'}<ArrowUpRight size={15} />
          </button>
        </section>
      })}
      <section className="apps-bottom">
        <ShieldCheck size={19} />
        <div><h2>登录信息留在官方应用</h2>
          <p>RealRun 只记录你确认登录的时间。收起窗口或关机都会保留这台虚拟手机的数据。</p>
        </div>
        <button className="button" disabled={locked} onClick={() => action('install_apk')}>
          <Download size={15} />安装本机 APK
        </button>
      </section>
    </div>
  </main>
}

function AndroidSetup({ snapshot, action, locked }: Pick<PanelProps, 'snapshot' | 'action'> & {locked: boolean}) {
  const [accepted, setAccepted] = useState(false)
  const { android } = snapshot
  if (android.ready || !android.setupSize) return null
  const preparing = snapshot.busy && snapshot.task.action === 'setup_android'
  const size = (android.setupSize / 1e9).toFixed(2)
  return <div className="android-download">
    <h3>准备 Android 15</h3>
    <p>从 Google 下载模拟器、设备工具和系统镜像，共 {size} GB。建议预留 12 GB 空间。已有 SDK 可直接在下方填写路径并保存。</p>
    <p className="runtime-path" title={android.setupPath}>{android.setupPath}</p>
    <label className="check-option">
      <input type="checkbox" disabled={locked} checked={accepted} onChange={e => setAccepted(e.target.checked)} />
      <span>我已阅读并接受 <a href="https://developer.android.com/studio/terms" target="_blank" rel="noopener noreferrer">Android SDK 许可协议</a></span>
    </label>
    <button className="button primary" disabled={locked || !accepted} onClick={() => action('setup_android', {accepted})}>
      <Download size={15} />{preparing ? '正在准备 Android' : '下载并准备 Android'}
    </button>
  </div>
}

export function Preferences({ saved, ...props }: PanelProps & { saved: boolean }) {
  const { settings, snapshot, disabled, action, edit } = props
  const locked = snapshot.busy || disabled || snapshot.phoneBusy
  const { android, update } = snapshot
  const androidEnabled = settings.android_enabled === 'yes'
  const inputs = [
    { key: 'sdk', label: 'Android SDK', placeholder: android.sdk || '留空自动查找 SDK' },
    { key: 'avd', label: '虚拟设备名称', placeholder: 'RealRun_Android15' },
    { key: 'serial', label: '设备编号', placeholder: '留空自动匹配虚拟设备' },
    { key: 'android_home', label: '虚拟手机数据目录', placeholder: android.home || '默认使用 SDK 旁的 RealRunTest 目录' },
    { key: 'scrcpy', label: '手机窗口工具', placeholder: '留空自动下载并校验官方 scrcpy' },
  ] as const
  const input = (item: typeof inputs[number]) => <div className="field" key={item.key}>
    <label htmlFor={'setting-' + item.key}>{item.label}</label>
    <input id={'setting-' + item.key} disabled={locked} value={settings[item.key]} spellCheck={false}
      placeholder={item.placeholder} onChange={event => edit(item.key, event.target.value)} />
  </div>
  return <main className="page-content">
    <div className="page-inner">
      <div className="page-heading">
        <div><h1>设置</h1><p>偏好、收藏和设备数据保存在这台电脑上。</p></div>
        <button className="button primary" disabled={locked} onClick={() => action('save')}>
          {saved ? <Check size={16} /> : <Settings2 size={16} />}{saved ? '已保存' : '保存设置'}
        </button>
      </div>
      <section className="settings-section android-option">
        <div><h2 id="android-option-title"><Smartphone size={18} />Android 虚拟手机</h2>
          <p id="android-option-hint">{androidEnabled
            ? '已启用。关闭只会隐藏入口，已安装的应用和登录数据会保留。'
            : '可选功能。使用电脑模拟 Android，无需连接手机。首次使用需要 Android SDK。'}</p>
        </div>
        <button className="toggle" type="button" role="switch" aria-labelledby="android-option-title"
          aria-describedby="android-option-hint" aria-checked={androidEnabled} disabled={locked}
          onClick={() => action('toggle_android', { enabled: !androidEnabled })}><span /></button>
      </section>
      {androidEnabled && <>
      <section className="settings-section">
        <div><h2><Laptop size={17} />Android 环境</h2><p>{android.hint}</p></div>
        <div className="settings-fields">
          <AndroidSetup snapshot={snapshot} action={action} locked={locked} />
          {input(inputs[0])}
          <details open={!android.ready}>
            <summary>虚拟手机与工具路径</summary>
            {inputs.slice(1).map(input)}
            <p>更换数据目录或虚拟设备后，应用需要单独登录。</p>
            <button className="button" disabled={locked} onClick={() => action('prepare_phone')}>
              <Smartphone size={15} />{settings.scrcpy ? '检查本机窗口工具' : '准备或更新手机窗口工具'}
            </button>
          </details>
        </div>
      </section>
      <section className="settings-section">
        <div><h2><Smartphone size={17} />虚拟手机性能</h2><p>画面卡顿时可选轻量。重连窗口生效，图形加速需重启虚拟手机。</p></div>
        <div className="settings-fields">
          <div className="paired-fields">
            <div className="field">
              <label htmlFor="setting-android_gpu">图形加速</label>
              <select id="setting-android_gpu" disabled={locked} value={settings.android_gpu}
                onChange={event => edit('android_gpu', event.target.value)}>
                <option value="auto">自动选择（推荐）</option><option value="host">使用电脑显卡</option>
                <option value="swiftshader">软件兼容模式</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="setting-quality">窗口画质</label>
              <select id="setting-quality" disabled={locked} value={settings.android_quality}
                onChange={event => edit('android_quality', event.target.value)}>
                <option value="balanced">均衡 · 1280</option><option value="light">轻量 · 1040</option>
              </select>
            </div>
          </div>
          <div className="button-row">
            <button className="button" disabled={locked} onClick={() => action('restart_phone')}><RefreshCw size={15} />重启虚拟手机</button>
            {snapshot.phone.status === 'open' && <button className="button" disabled={locked} onClick={() => action('phone_reconnect')}>重连窗口</button>}
          </div>
        </div>
      </section>
      </>}
      <section className="settings-section">
        <div><h2><HardDrive size={17} />iPhone 与 iPad</h2><p>开始时自动挂载镜像。意外断线后可重新连接 USB 并恢复定位。</p></div>
        <div className="button-row">
          <button className="button" disabled={locked} onClick={() => action('mount')}>挂载镜像</button>
          <button className="button" disabled={locked} onClick={() => action('clear_location')}>恢复真实定位</button>
        </div>
      </section>
      <section className="settings-section">
        <div><h2><Download size={17} />程序更新</h2><p>从 GitHub Releases 下载，安装前校验 SHA256。</p></div>
        <div className="settings-fields">
          <div className="update-version"><span>当前版本 v{snapshot.version}</span>
            {update.status === 'latest' && <span className="success-text"><Check size={15} />已是最新版本</span>}
            {['available','ready'].includes(update.status) && <span>发现新版本 v{update.version}</span>}
          </div>
          <div className="button-row">
            <button className="button" disabled={locked} onClick={() => action('check_update')}><RefreshCw size={15} />检查更新</button>
            {update.status === 'available' && <button className="button primary" disabled={locked} onClick={() => action('download_update')}>下载新版本</button>}
            {update.status === 'ready' && <button className="button primary" disabled={locked} onClick={() => action('install_update')}>退出并安装</button>}
          </div>
        </div>
      </section>
    </div>
  </main>
}
