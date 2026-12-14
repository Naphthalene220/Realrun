import { useEffect, useRef, useState } from 'react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { Crosshair, Expand, Map as MapIcon, LocateFixed, Shrink, ExternalLink } from 'lucide-react'
import { api, type Fix } from './api'

const mapFiles: Record<string, string> = {
  'ZJGroute.txt': 'zjg', 'ZJGWestTrack.geojson': 'zjg', 'YQroute.txt': 'yuquan', 'HNroute.txt': 'haining',
}
const routeNames: Record<string, string> = {
  'ZJGroute.txt': '紫金港', 'ZJGWestTrack.geojson': '紫金港西田径场', 'YQroute.txt': '玉泉', 'HNroute.txt': '海宁',
}
const position = (point: Fix): L.LatLngTuple => [point.latitude, point.longitude]
const frame = (map: L.Map, bounds: L.LatLngBounds) =>
  map.fitBounds(bounds, { padding: [32, 30], maxZoom: 19, animate: false })

// Keep finished segments on the map. Reproject only the newest segment on each update.
const segmentSize = 256
class Trail {
  private paths: L.Polyline[] = []
  private count = 0
  private last: Fix | undefined

  constructor(private map: L.Map) {}

  draw(points: Fix[]) {
    if (this.count && points[this.count - 1] !== this.last) {
      this.paths.forEach(line => line.remove())
      this.paths = []
      this.count = 0
    }
    for (let index = Math.floor(Math.max(0, this.count - 1) / segmentSize); index * segmentSize < points.length; index++) {
      const start = index * segmentSize
      const chunk = points.slice(start, start + segmentSize + 1).map(position)
      if (!this.paths[index]) {
        this.paths[index] = L.polyline(chunk, { color: '#f2b85b', weight: 5, opacity: 1, interactive: false }).addTo(this.map)
      } else {
        this.paths[index].setLatLngs(chunk)
      }
    }
    this.count = points.length
    this.last = points.at(-1)
  }
}

export function campusStyle(kind: string, value: string): L.PathOptions {
  if (kind === 'building') return { color: '#35424b', weight: 1, fillColor: '#2b3942', fillOpacity: 1 }
  if (kind === 'natural') return { color: '#244450', weight: 1, fillColor: '#203d49', fillOpacity: 1 }
  if (kind === 'waterway') return { color: '#244450', weight: 3 }
  if (kind === 'leisure') return { color: '#344b40', weight: 1, fillColor: '#294338', fillOpacity: .9 }
  const narrow = ['footway', 'path', 'steps'].includes(value)
  return { color: narrow ? '#435a5b' : '#586c70', weight: narrow ? 2 : 5, opacity: .9 }
}

type MapProps = { route: string; points: Fix[]; standalone?: boolean; onWindow: () => void }

export function MapView({ route, points, standalone = false, onWindow }: MapProps) {
  const container = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const plan = useRef<L.Polyline | null>(null)
  const trail = useRef<Trail | null>(null)
  const marker = useRef<L.Marker | null>(null)
  const base = useRef<L.LayerGroup | null>(null)
  const bounds = useRef<L.LatLngBounds | null>(null)
  const start = useRef<L.LatLngTuple | null>(null)
  const latest = useRef(points)
  latest.current = points
  const [length, setLength] = useState(0)
  const [follow, setFollow] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [onlineBase, setOnlineBase] = useState(false)
  const [mapError, setMapError] = useState('')

  useEffect(() => {
    if (!container.current) return
    const instance = L.map(container.current, {
      zoomControl: false, attributionControl: true, zoomSnap: .25, maxZoom: 20, minZoom: 1,
    }).setView([30.3077, 120.0785], 17)
    instance.attributionControl.setPrefix(false)
    instance.attributionControl.addAttribution('<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener noreferrer">© OpenStreetMap contributors</a>')
    L.control.zoom({position: 'bottomright'}).addTo(instance)
    instance.createPane('campus').style.zIndex = '250'
    base.current = L.layerGroup().addTo(instance)
    plan.current = L.polyline([], { color: '#a0aeb8', weight: 3, dashArray: '5 6', opacity: .95, interactive: false }).addTo(instance)
    trail.current = new Trail(instance)
    marker.current = L.marker([30.3077, 120.0785], {
      icon: L.divIcon({ className: 'live-marker', html: '<i></i>', iconSize: [18, 18], iconAnchor: [9, 9] }),
      interactive: false, keyboard: false,
    })
    instance.on('dragstart', () => setFollow(false))
    map.current = instance
    const resize = new ResizeObserver(() => instance.invalidateSize({animate: false}))
    resize.observe(container.current)
    return () => {
      resize.disconnect()
      instance.remove()
      map.current = null
    }
  }, [])

  useEffect(() => {
    let active = true
    setMapError('')
    setLength(0)
    setFollow(false)
    bounds.current = start.current = null
    plan.current?.setLatLngs([])
    marker.current?.remove()
    api.route(route).then(data => {
      if (!active || !map.current) return
      if (!data.coordinates.length) throw Error('路线没有可用的坐标')
      plan.current?.setLatLngs(data.coordinates)
      setLength(data.length)
      start.current = data.coordinates[0]
      bounds.current = L.latLngBounds(data.coordinates)
      frame(map.current, bounds.current)
      const last = latest.current.at(-1)
      marker.current?.setLatLng(last ? position(last) : start.current).addTo(map.current)
    }).catch(error => { if (active) setMapError(error.message) })
    return () => { active = false }
  }, [route])

  const campus = mapFiles[route] || 'zjg'
  useEffect(() => {
    const request = new AbortController()
    base.current?.clearLayers()
    fetch('/maps/' + campus + '.geojson', { signal: request.signal }).then(response => {
      if (!response.ok) throw Error('校园底图暂不可用，仍可查看轨迹。')
      return response.json()
    }).then(data => {
      if (request.signal.aborted || !base.current) return
      L.geoJSON(data, {
        pane: 'campus',
        style: feature => campusStyle(feature?.properties.kind, feature?.properties.value),
        onEachFeature: (feature, layer) => {
          if (!feature.properties.name) return
          const label = document.createElement('span')
          label.textContent = feature.properties.name
          layer.bindTooltip(label, { sticky: true, direction: 'top' })
        },
      }).addTo(base.current)
    }).catch(error => { if (!request.signal.aborted) setMapError(error.message) })
    return () => request.abort()
  }, [campus])

  useEffect(() => {
    trail.current?.draw(points)
    const last = points.at(-1)
    if (!last && start.current) marker.current?.setLatLng(start.current)
    if (!last || !map.current) return
    const location = position(last)
    marker.current?.setLatLng(location)
    if (follow) map.current.panTo(location, { animate: false })
  }, [points, follow])

  useEffect(() => {
    const instance = map.current
    if (!instance) return
    if (!onlineBase) {
      base.current?.addTo(instance)
      return
    }
    const tiles = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', { maxZoom: 20, maxNativeZoom: 19 })
    const offline = () => {
      setOnlineBase(false)
      setMapError('在线底图未能加载，已切回校园底图。')
    }
    base.current?.remove()
    tiles.once('tileerror', offline)
    tiles.addTo(instance)
    return () => {
      tiles.off('tileerror', offline)
      tiles.remove()
    }
  }, [onlineBase])

  useEffect(() => {
    function close(event: KeyboardEvent) {
      if (event.key === 'Escape') setExpanded(false)
    }
    if (expanded) document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [expanded])

  const lengthText = length >= 1000 ? (length / 1000).toFixed(2) + ' km' : length.toFixed(1) + ' m'
  return <section className={'map-section' + (expanded ? ' map-expanded' : '')} aria-label="实时路径地图">
    <div className="map-topbar">
      <div><h2>实时跑步路径</h2>
        <p>{routeNames[route] || '已选路线'}{length > 0 ? ' · 路线长 ' + lengthText : ''}</p>
      </div>
      <div className="map-actions">
        <button className="icon-button" title="查看完整路线" aria-label="查看完整路线" onClick={() => {
          setFollow(false)
          if (bounds.current && map.current) frame(map.current, bounds.current)
        }}><LocateFixed size={17} /></button>
        <button className="icon-button" aria-label={expanded ? '还原地图' : '展开地图'} title={expanded ? '还原地图 (Esc)' : '展开地图'}
          onClick={() => setExpanded(!expanded)}>{expanded ? <Shrink size={17} /> : <Expand size={17} />}</button>
        {!standalone && <button className="icon-button" aria-label="独立路径窗口" title="独立路径窗口" onClick={onWindow}>
          <ExternalLink size={17} /></button>}
      </div>
    </div>
    <div className="map-canvas" ref={container} data-testid="live-map" />
    {mapError && <div className="map-notice" role="status">{mapError}</div>}
    <div className="map-legend">
      <span><i className="legend-line planned" />计划路线</span>
      <span><i className="legend-line" />已走轨迹</span>
      <span><i className="legend-dot" />当前位置</span>
      <label className="follow-control"><input type="checkbox" checked={follow} onChange={event => setFollow(event.target.checked)} />
        <Crosshair size={14} />跟随位置</label>
      <button className="quiet-button" aria-pressed={onlineBase} title={onlineBase ? '切换到离线校园底图' : '切换到在线街道地图'}
        onClick={() => { setMapError(''); setOnlineBase(!onlineBase) }}>
        <MapIcon size={14} />{onlineBase ? '在线底图' : '校园底图'}</button>
    </div>
  </section>
}
