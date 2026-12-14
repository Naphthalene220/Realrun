import { useEffect, useRef, useState, type FormEvent } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { Bookmark, Check, ClipboardCheck, Earth, GraduationCap, LoaderCircle, LocateFixed, MapPin, Play, Search, Square, X } from 'lucide-react'
import { api, type Action, type GeoPoint, type Place, type Snapshot } from './api'
import { apps, PhoneControls } from './Controls'
import { campusStyle } from './MapView'

const WORLD: [number, number] = [22, 12]

function WorldMap({ home, point, focus, onChoose }: {
  home: Place
  point: GeoPoint
  focus: GeoPoint
  onChoose: (point: GeoPoint) => void
}) {
  const canvas = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const marker = useRef<L.Marker | null>(null)
  const initial = useRef(focus)
  const choose = useRef(onChoose)
  choose.current = onChoose
  const [mapLoading, setMapLoading] = useState(true)
  const [mapError, setMapError] = useState(false)

  useEffect(() => {
    if (!canvas.current) return
    const animated = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const view = L.map(canvas.current, { zoomControl: false, worldCopyJump: true, minZoom: 1,
      zoomAnimation: animated, fadeAnimation: animated })
      .setView([initial.current.latitude, initial.current.longitude], 15)
    map.current = view
    const updateZoom = () => { view.getContainer().dataset.zoom = String(view.getZoom()) }
    updateZoom()
    view.on('zoomend', updateZoom)
    view.attributionControl.setPrefix(false)
    L.control.zoom({ position: 'bottomright' }).addTo(view)
    // Keep the bundled campus geometry underneath the network tiles, including offline.
    const local = new AbortController()
    view.createPane('offline').style.zIndex = '180'
    fetch('/maps/zjg.geojson', {signal: local.signal})
      .then(response => response.json()).then(data => {
        if (local.signal.aborted) return
        L.geoJSON(data, {
          pane: 'offline', interactive: false,
          style: feature => campusStyle(feature?.properties.kind, feature?.properties.value),
        }).addTo(view)
      }).catch(() => { /* Online tiles and coordinate selection work independently. */ })
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a>',
    })
    tiles.on('loading', () => {
      setMapLoading(true)
      setMapError(false)
    })
    tiles.on('load', () => setMapLoading(false))
    tiles.on('tileerror', () => setMapError(true))
    tiles.addTo(view)
    view.on('click', (event: L.LeafletMouseEvent) => {
      const point = event.latlng.wrap()
      choose.current({ latitude: point.lat, longitude: point.lng })
    })
    const resize = new ResizeObserver(entries => {
      if (entries[0].contentRect.width > 0) view.invalidateSize({animate: false})
    })
    resize.observe(canvas.current)
    return () => {
      local.abort()
      resize.disconnect()
      view.remove()
      marker.current = null
      map.current = null
    }
  }, [])

  useEffect(() => {
    if (!map.current) return
    const position: [number, number] = [point.latitude, point.longitude]
    if (!marker.current) {
      marker.current = L.marker(position, {
        icon: L.divIcon({ className: 'world-marker', html: '<i></i>', iconSize: [32, 42], iconAnchor: [16, 42] }),
        keyboard: false, interactive: false,
      }).addTo(map.current)
    } else {
      marker.current.setLatLng(position)
      if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
        marker.current.getElement()?.firstElementChild?.animate(
          [{translate: '0 -10px', opacity: .35}, {translate: '0 1px', offset: .7}, {translate: '0 0', opacity: 1}],
          {duration: 235, easing: 'ease-out'})
      }
    }
  }, [point])

  useEffect(() => {
    if (!map.current) return
    const animate = !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    map.current.setView([focus.latitude, focus.longitude], 15, { animate })
  }, [focus])

  return <div className="point-map">
    <div className="point-map-canvas" ref={canvas} data-testid="world-map" aria-label="世界地图" />
    <div className="world-reset">
      <button className="button" aria-label="回到紫金港" title="查看紫金港，不改变选点"
        onClick={() => map.current?.setView([home.latitude, home.longitude], 15)}><GraduationCap size={16} />紫金港</button>
      <button className="button" onClick={() => map.current?.setView(WORLD, 2)}><Earth size={15} />全球视图</button>
      <button className="button" title="回到选点" aria-label="回到选点"
        onClick={() => map.current?.setView([point.latitude, point.longitude], 15)}><LocateFixed size={15} /></button>
    </div>
    {(mapError || mapLoading) && <p className="point-map-warning" role="status">
      {mapError ? '部分地图暂时不可用，可以继续搜索地点或输入坐标。' : '正在加载地图…'}
    </p>}
  </div>
}

type PointLocationProps = {
  backend: string
  snapshot: Snapshot
  disabled: boolean
  onBackend: (name: string) => void
  app: string
  onAction: Action
}

export function PointLocation({ backend, snapshot, disabled, onBackend, onAction, app }: PointLocationProps) {
  const session = snapshot.point
  const holding = session.status === 'starting' || session.status === 'active'
  const [target, setTarget] = useState<GeoPoint & {label?: string}>(session.target ?? snapshot.home)
  const [focus, setFocus] = useState<GeoPoint>(session.target ?? snapshot.home)
  const [query, setQuery] = useState('')
  const [places, setPlaces] = useState<Place[]>([])
  const [searched, setSearched] = useState(false)
  const [searching, setSearching] = useState(false)
  const [searchError, setSearchError] = useState('')
  const [naming, setNaming] = useState(false)
  const [label, setLabel] = useState(target.label ?? '')
  const [moveError, setMoveError] = useState(false)
  const [openApp, setOpenApp] = useState(false)
  const request = useRef(0)
  const queued = useRef<GeoPoint | null>(null)
  const moving = useRef(false)
  const applied = session.applied
  const confirmed = holding && applied && target?.latitude === applied.latitude && target?.longitude === applied.longitude
  const android = backend === 'android'
  const locked = disabled || snapshot.busy || snapshot.phoneBusy
  const appKey = app === 'ding' ? 'ding' : 'tyys'

  function resetSearch(value: string) {
    request.current++
    setSearching(false)
    setSearched(false)
    setSearchError('')
    setPlaces([])
    setQuery(value)
  }

  async function choose(point: GeoPoint) {
    setTarget(point)
    setMoveError(false)
    setNaming(false)
    setLabel('label' in point && typeof point.label === 'string' ? point.label.slice(0, 80) : '')
    if (!holding || snapshot.stopping) return
    queued.current = point
    if (moving.current) return
    moving.current = true
    try {
      while (queued.current) {
        const active = queued.current
        queued.current = null
        const success = await onAction('point_move', { ...active })
        setMoveError(!success)
      }
    } finally {
      moving.current = false
    }
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!query.trim() || searching) return
    const id = ++request.current
    setSearching(true)
    setSearchError('')
    setPlaces([])
    try {
      const result = await api.search(query.trim())
      if (id === request.current) {
        setPlaces(result.places)
        setSearched(true)
      }
    } catch (error) {
      if (id === request.current) setSearchError((error as Error).message)
    } finally {
      if (id === request.current) setSearching(false)
    }
  }

  function pickResult(place: Place) {
    setFocus({...place})
    resetSearch(place.label.slice(0, 160))
    void choose(place)
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (target && label.trim() && await onAction('save_place', {...target, label: label.trim()})) setNaming(false)
  }

  function stop() {
    queued.current = null
    void onAction('stop')
  }

  return <section className="point-workspace" aria-label="定点定位">
    <aside className="point-inspector">
      <div className="point-heading">
        <h1>定点定位</h1>
        <p>点击地图选点，或搜索全球地点。</p>
      </div>
      <div className="field">
        <label htmlFor="point-backend">设备</label>
        <div className="point-device">
          <select id="point-backend" value={backend} disabled={locked} onChange={event => onBackend(event.target.value)}>
            <option value="ios">iPhone / iPad</option>
            {snapshot.settings.android_enabled === 'yes' && <option value="android">Android 模拟器</option>}
          </select>
          <button className="button" title="检查设备" aria-label="检查设备" disabled={locked} onClick={() => onAction('check')}><ClipboardCheck size={17} /></button>
        </div>
        {android && snapshot.android.ready && <PhoneControls snapshot={snapshot} action={onAction} disabled={disabled} />}
      </div>
      <form className="point-search" role="search" onSubmit={search}>
        <label htmlFor="point-search">搜索地点</label>
        <div className="point-search-row">
          <input id="point-search" type="search" maxLength={160} value={query} placeholder="城市、地址或纬度, 经度" onChange={event => resetSearch(event.target.value)} />
          <button className="button" aria-label="搜索" title="搜索" disabled={searching || !query.trim()}>
            {searching ? <LoaderCircle className="spin" size={17} /> : <Search size={17} />}</button>
        </div>
        <span className="field-hint">在线搜索由 <a href="https://github.com/komoot/photon" target="_blank" rel="noopener noreferrer">Photon</a> 提供。</span>
        {searching && <p role="status">正在搜索…</p>}
        {searchError && <p role="alert">{searchError}</p>}
        {searched && !searching && !searchError && !places.length && <p role="status">未找到地点，试试更完整的地址。</p>}
        {!!places.length && <ul className="point-results" aria-label="搜索结果">
          {places.map((place, index) => <li key={place.label + index}><button type="button" onClick={() => pickResult(place)}><MapPin size={15} /><span>{place.label}</span></button></li>)}
        </ul>}
      </form>
      <div className="point-selection">
        <div className="point-status" role="status" data-testid="point-status">
          {snapshot.stopping && holding ? '正在停止' : confirmed ? '定点定位中' :
            holding && moveError ? '位置切换失败，请重新选点' : holding && snapshot.login ? '等待登录' :
            holding ? '正在设置位置' : '已选位置'}
        </div>
        {target.label && <div className="selected-place"><MapPin size={15} /><span>{target.label}</span></div>}
        <output className="point-coordinates">{target.latitude.toFixed(6)}, {target.longitude.toFixed(6)}</output>
        {android && !holding && <label className="check-option">
          <input type="checkbox" disabled={locked} checked={openApp} onChange={event => setOpenApp(event.target.checked)} />
          同时打开{apps[appKey].name}
        </label>}
        {holding ? <button className="button danger" disabled={snapshot.stopping} onClick={stop}><Square size={15} />停止定位</button> :
          <button className="button primary" disabled={locked || !target}
            onClick={() => target && onAction('point_start', { ...target, ...(android && openApp ? {app: appKey} : {}) })}>
            <Play size={16} />{android && !snapshot.android.ready ? '准备 Android' : '开始定点定位'}</button>}
        {confirmed && <span className="field-hint">继续点选地图即可切换位置。</span>}
        {target && !naming && <button className="text-button" disabled={disabled} onClick={() => setNaming(true)}>
          <Bookmark size={14} />收藏地点</button>}
        {target && naming && <form className="bookmark-form" onSubmit={save}>
          <input autoFocus aria-label="地点名称" maxLength={80} placeholder="地点名称" value={label} onChange={event => setLabel(event.target.value)} />
          <div className="button-row">
            <button className="button" disabled={disabled || !label.trim()}><Check size={14} />保存地点</button>
            <button className="quiet-button" type="button" onClick={() => setNaming(false)}>取消</button>
          </div>
        </form>}
      </div>
      {!!snapshot.places.length && <section className="saved-places">
        <h2>我的收藏</h2>
        {snapshot.places.map(place => <div className="saved-place" key={JSON.stringify(place)}>
          <button className="quiet-button" title={place.label} onClick={() => pickResult(place)}>
            <Bookmark size={14} /><span>{place.label}</span>
          </button>
          <button className="icon-button" aria-label={'移除收藏 ' + place.label} title="移除收藏" disabled={disabled}
            onClick={() => onAction('remove_place', {...place})}><X size={15} /></button>
        </div>)}
      </section>}
    </aside>
    <WorldMap home={snapshot.home} point={target} focus={focus} onChoose={point => { resetSearch(''); void choose(point) }} />
  </section>
}
