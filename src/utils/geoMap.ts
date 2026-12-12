export interface Coordinates { latitude: number; longitude: number }
export interface MapPoint { x: number; y: number }
export interface MapView extends MapPoint { width: number; height: number }
export type GeoFormat = 'PlusCode' | 'MGRS'

export const worldView: Readonly<MapView> = { x: 0, y: 0, width: 360, height: 180 }
export const maxZoom = 64

function clamp(value: number, min: number, max: number) {
  return Math.min(Math.max(value, min), max)
}

export function project({ latitude, longitude }: Coordinates): MapPoint {
  return { x: longitude + 180, y: 90 - latitude }
}

export function unproject({ x, y }: MapPoint): Coordinates {
  return { latitude: 90 - y, longitude: x - 180 }
}

export function clampView(view: MapView): MapView {
  return {
    ...view,
    x: clamp(view.x, 0, worldView.width - view.width),
    y: clamp(view.y, 0, worldView.height - view.height),
  }
}

export function panView(view: MapView, x: number, y: number): MapView {
  return clampView({ ...view, x: view.x + x, y: view.y + y })
}

export function zoomView(view: MapView, factor: number, anchor: MapPoint): MapView {
  const width = clamp(view.width / factor, worldView.width / maxZoom, worldView.width)
  const scale = width / view.width
  return clampView({
    x: anchor.x + (view.x - anchor.x) * scale,
    y: anchor.y + (view.y - anchor.y) * scale,
    width,
    height: view.height * scale,
  })
}

export function isInView(view: MapView, { x, y }: MapPoint) {
  return x >= view.x && x <= view.x + view.width && y >= view.y && y <= view.y + view.height
}

export function pointInView(
  view: MapView, bounds: Pick<DOMRect, 'left' | 'top' | 'width' | 'height'>,
  clientX: number, clientY: number,
): MapPoint {
  return {
    x: view.x + view.width * clamp((clientX - bounds.left) / bounds.width, 0, 1),
    y: view.y + view.height * clamp((clientY - bounds.top) / bounds.height, 0, 1),
  }
}

export function parseCoordinates(latitude: string, longitude: string): Coordinates | null {
  const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/
  if (!decimal.test(latitude.trim()) || !decimal.test(longitude.trim())) return null
  const lat = Number(latitude)
  const lon = Number(longitude)
  if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return null
  return { latitude: lat, longitude: lon }
}

export function formatGeoSelection({ latitude, longitude }: Coordinates, format: GeoFormat) {
  return `${latitude},${longitude},${format}`
}
