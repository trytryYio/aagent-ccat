<script setup lang="ts">
import { ref } from 'vue'
import CameraCapture from './CameraCapture.vue'

const emit = defineEmits<{
  select: [file: File]
  dismiss: []
}>()

const fileInput = ref<HTMLInputElement | null>(null)
const mode = ref<'choose' | 'camera'>('choose')

function openFilePicker() {
  fileInput.value?.click()
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  if (input.files && input.files.length > 0) {
    emit('select', input.files[0])
    input.value = ''
  }
}

function onCapture(file: File) {
  emit('select', file)
}

function onBackdropClick(e: MouseEvent) {
  if ((e.target as HTMLElement).classList.contains('dialog-backdrop')) {
    emit('dismiss')
  }
}
</script>

<template>
  <div
    class="dialog-backdrop fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4"
    @click="onBackdropClick"
  >
    <CameraCapture
      v-if="mode === 'camera'"
      @capture="onCapture"
      @cancel="mode = 'choose'"
      @fallback-gallery="openFilePicker"
    />

    <div v-else class="bg-surface rounded-2xl p-6 shadow-xl w-[min(92vw,340px)]">
      <h3 class="text-base font-semibold text-on-surface mb-4">选择图片来源</h3>
      <div class="grid grid-cols-2 gap-3">
        <button
          class="flex flex-col items-center gap-2 py-4 rounded-xl text-sm font-medium text-on-surface hover:bg-surface-variant transition-colors"
          @click="mode = 'camera'"
        >
          <svg class="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.5">
            <path stroke-linecap="round" stroke-linejoin="round" d="M6.827 6.175A2.31 2.31 0 015.186 7.23c-.38.054-.757.112-1.134.175C2.999 7.58 2.25 8.507 2.25 9.574V18a2.25 2.25 0 002.25 2.25h15A2.25 2.25 0 0021.75 18V9.574c0-1.067-.75-1.994-1.802-2.169a47.865 47.865 0 00-1.134-.175 2.31 2.31 0 01-1.64-1.055l-.822-1.316a2.192 2.192 0 00-1.736-1.039 48.774 48.774 0 00-5.232 0 2.192 2.192 0 00-1.736 1.039l-.821 1.316z" />
            <path stroke-linecap="round" stroke-linejoin="round" d="M16.5 12.75a4.5 4.5 0 11-9 0 4.5 4.5 0 019 0z" />
          </svg>
          拍照
        </button>
        <button
          class="flex flex-col items-center gap-2 py-4 rounded-xl text-sm font-medium text-on-surface hover:bg-surface-variant transition-colors"
          @click="openFilePicker"
        >
          <svg class="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.5">
            <path stroke-linecap="round" stroke-linejoin="round" d="M3 16.5v2.25A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75V16.5m-13.5-9L12 3m0 0l4.5 4.5M12 3v13.5" />
          </svg>
          相册上传
        </button>
      </div>
      <p class="text-xs text-on-surface-variant/60 mt-3 leading-relaxed">
        拍照会调用设备摄像头（手机优先后置），相册上传支持 jpg / png / webp。
      </p>
      <div class="flex justify-end mt-4">
        <button
          class="text-sm font-medium text-on-surface-variant hover:text-on-surface transition-colors"
          @click="emit('dismiss')"
        >
          取消
        </button>
      </div>
    </div>

    <input
      ref="fileInput"
      type="file"
      accept="image/jpeg,image/png,image/webp"
      class="hidden"
      @change="onFileChange"
    />
  </div>
</template>
