import { shallowRef } from 'vue'
import { toast } from 'vue-sonner'

type Notice = 'success' | 'error' | 'info' | 'warning'
const titles = { success: '操作成功', error: '操作失败', info: '提示', warning: '请注意' }

export function notify(type: Notice, message: string) {
  toast[type](titles[type], {
    description: message,
    duration: type === 'error' ? 6000 : 4000,
    classes: { toast: 'tagfile-notification ' + type },
  })
}

interface Prompt {
  title: string
  message: string
  confirm: string
  cancel: string
  finish: (accepted: boolean) => void
}

export const prompt = shallowRef<Prompt>()
export function confirmAction(message: string, title: string, confirm = '确定', cancel = '取消') {
  prompt.value?.finish(false)
  return new Promise<void>((resolve, reject) => {
    prompt.value = {
      message,
      title,
      confirm,
      cancel,
      finish(accepted) {
        prompt.value = undefined
        if (accepted) resolve()
        else reject(new Error('cancel'))
      },
    }
  })
}
