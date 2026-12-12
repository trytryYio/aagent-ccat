<script setup lang="ts">
import { onBeforeUnmount, ref, nextTick } from 'vue'

const emit = defineEmits<{
  capture: [file: File]
  fallbackGallery: []
  cancel: []
}>()

const videoEl = ref<HTMLVideoElement | null>(null)
const status = ref<'starting' | 'live' | 'error'>('starting')
const errorText = ref('')
const hint = ref('')

function describeError(err: unknown): string {
  const e = err as DOMException | undefined
  switch (e?.name) {
    case 'NotAllowedError':
    case 'SecurityError':
      return '摄像头权限被拒绝。请在浏览器地址栏的摄像头图标里允许访问后重试。'
    case 'NotFoundError':
    case 'OverconstrainedError':
      return '没有检测到可用摄像头。可以直接从相册选图。'
    case 'NotReadableError':
      return '摄像头被其他程序占用，关掉占用它的应用后重试。'
    default:
      return e?.message || '无法启动摄像头。'
  }
}

async function start() {
  status.value = 'starting'
  errorText.value = ''
  hint.value = ''
  if (!window.isSecureContext) {
    status.value = 'error'
    errorText.value = '当前页面不是安全上下文（需 https 或 localhost），浏览器禁止调用摄像头。'
    return
  }
  if (!navigator.mediaDevices?.getUserMedia) {
    status.value = 'error'
    errorText.value = '当前浏览器不支持实时摄像头，请用相册上传。'
    return
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: 'environment' }, width: { ideal: 1280 }, height: { ideal: 960 } },
      audio: false,
    })
    await nextTick()
    if (videoEl.value) {
      videoEl.value.srcObject = stream
      await videoEl.value.play()
    }
    activeStream = stream
    status.value = 'live'
  } catch (err) {
    status.value = 'error'
    errorText.value = describeError(err)
    hint.value = '可以改用相册上传，或在浏览器地址栏的摄像头图标里允许访问。'
  }
}

let activeStream: MediaStream | null = null

function stop() {
  activeStream?.getTracks().forEach((t) => t.stop())
  activeStream = null
}

function shoot() {
  const video = videoEl.value
  if (!video || !video.videoWidth) return
  const canvas = document.createElement('canvas')
  canvas.width = video.videoWidth
  canvas.height = video.videoHeight
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.drawImage(video, 0, 0, canvas.width, canvas.height)
  canvas.toBlob(
    (blob) => {
      if (!blob) return
      stop()
      emit('capture', new File([blob], `camera-${Date.now()}.jpg`, { type: 'image/jpeg' }))
    },
    'image/jpeg',
    0.92,
  )
}

function close() {
  stop()
  emit('cancel')
}

onBeforeUnmount(stop)

start()
</script>

<template>
  <div class="bg-surface rounded-2xl p-5 shadow-xl w-[min(92vw,520px)]">
    <h3 class="text-base font-semibold text-on-surface mb-3">拍照识图</h3>

    <div class="relative rounded-xl overflow-hidden bg-black/80 aspect-[4/3] flex items-center justify-center">
      <video
        v-show="status === 'live'"
        ref="videoEl"
        class="w-full h-full object-cover"
        autoplay
        playsinline
        muted
      />
      <p v-if="status === 'starting'" class="text-sm text-white/80">正在启动摄像头…</p>
      <div v-if="status === 'error'" class="px-4 text-center">
        <p class="text-sm text-white/90 leading-relaxed">{{ errorText }}</p>
        <p v-if="hint" class="text-xs text-white/60 mt-1">{{ hint }}</p>
      </div>
    </div>

    <div class="flex items-center justify-between mt-4">
      <button
        class="text-sm font-medium text-on-surface-variant hover:text-on-surface transition-colors"
        @click="close"
      >
        取消
      </button>
      <div class="flex items-center gap-3">
        <button
          v-if="status === 'error'"
          class="px-4 py-2 rounded-lg text-sm font-medium text-on-surface hover:bg-surface-variant transition-colors"
          @click="emit('fallbackGallery')"
        >
          从相册选
        </button>
        <button
          class="px-5 py-2 rounded-full text-sm font-semibold text-white bg-primary disabled:opacity-40 transition-opacity"
          :disabled="status !== 'live'"
          @click="shoot"
        >
          拍照
        </button>
      </div>
    </div>
  </div>
</template>
