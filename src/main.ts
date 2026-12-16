import { i18n, t as tr } from './i18n'
import { createApp } from 'vue'
import { getCurrentWindow } from '@serpens-app/api/window'
import { isSerpens } from '@serpens-app/api/core'
import App from './App.vue'
import TrayMenu from './components/TrayMenu.vue'
import './assets/app.css'

async function start() {
  const label = isSerpens() ? await getCurrentWindow().label() : 'main'
  createApp(label === 'tray' ? TrayMenu : App)
    .use(i18n)
    .mount('#app')
}

void start().catch(() => {
  document.getElementById('app')!.textContent = tr('cannotConnectToTheDesktopWindow')
})
