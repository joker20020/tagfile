import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/dist/index.css'
import 'element-plus/theme-chalk/dark/css-vars.css'
import { getCurrentWindow } from '@serpens-app/api/window'
import { isSerpens } from '@serpens-app/api/core'
import App from './App.vue'
import TrayMenu from './components/TrayMenu.vue'
import './assets/app.css'

async function start() {
  const label = isSerpens() ? await getCurrentWindow().label() : 'main'
  createApp(label === 'tray' ? TrayMenu : App).use(ElementPlus, { locale: zhCn, size: 'small' }).mount('#app')
}

void start().catch(() => {
  document.getElementById('app')!.textContent = '无法连接桌面窗口，请重启 Tagfile。'
})
