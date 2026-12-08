import { getBaseUrl } from '../api/client'

/**
 * 解析候选商品图片 URL。
 * - 绝对 URL（http(s)://、blob:、data:）原样返回（如李宁 CDN 真实图）。
 * - 相对路径（/api/v1/images/xxx.jpg）拼到后端 baseUrl 下，由后端静态服务。
 * 解决 candidates 携带相对路径时浏览器无法直接加载的问题。
 */
export function resolveImageUrl(url?: string | null): string {
  if (!url) return ''
  if (/^(https?:|blob:|data:)/i.test(url)) return url
  const base = getBaseUrl().replace(/\/+$/, '')
  return base + (url.startsWith('/') ? url : '/' + url)
}

/**
 * 商品图加载失败时的占位图（内联 SVG，不依赖网络）。
 * 背景色跟随深/浅色主题的中性灰，避免出现「白框破图」。
 */
export const FALLBACK_IMAGE =
  'data:image/svg+xml;utf8,' +
  encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="240" height="240" viewBox="0 0 240 240">
      <rect width="240" height="240" fill="#E8E6E1"/>
      <g fill="none" stroke="#B5B0A6" stroke-width="6" stroke-linecap="round">
        <path d="M70 150 h100"/>
        <path d="M78 150 c0-16 8-26 22-30 l30-8 24 18 h18 c12 0 20 8 20 20"/>
      </g>
      <text x="120" y="190" text-anchor="middle" font-size="16" fill="#8C8578"
            font-family="system-ui, -apple-system, 'Segoe UI', sans-serif">暂无图片</text>
    </svg>`,
  )

/**
 * img 的 onerror 兜底：第一次失败时换成内联占位图，避免无限 onerror 循环。
 */
export function useImageFallback(event: Event): void {
  const el = event.target as HTMLImageElement | null
  if (!el || el.dataset.fallback === '1') return
  el.dataset.fallback = '1'
  el.src = FALLBACK_IMAGE
}