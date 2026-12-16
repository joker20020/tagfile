import { t as tr } from '@/i18n'
import { shallowRef } from 'vue'
import { toast } from 'vue-sonner'

type Notice = 'success' | 'error' | 'info' | 'warning'
const titles = {
  get success() {
    return tr('success')
  },
  get error() {
    return tr('actionFailed')
  },
  get info() {
    return tr('info')
  },
  get warning() {
    return tr('attention')
  },
}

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
export function confirmAction(message: string, title: string, confirm = tr('ok'), cancel = tr('cancel')) {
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
