import { ElNotification } from 'element-plus'

type Notice = 'success' | 'error' | 'info' | 'warning'
const titles = { success: '操作成功', error: '操作失败', info: '提示', warning: '请注意' }

export function notify(type: Notice, message: string) {
  ElNotification({
    type, title: titles[type], message, position: 'bottom-right',
    duration: type === 'error' ? 6000 : 4000,
    customClass: 'tagfile-notification' + (type === 'error' ? ' error' : ''),
  })
}
