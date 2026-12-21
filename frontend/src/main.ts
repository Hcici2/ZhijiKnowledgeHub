import { createApp, h } from 'vue'
import './style.css'
import App from './App.vue'

import WorkspaceGate from './WorkspaceGate.vue'
if (import.meta.env.VITE_ACCOUNT_LAB === '1') {
  createApp({render:()=>h(WorkspaceGate,{},()=>h(App))}).mount('#app')
} else createApp(App).mount('#app')
