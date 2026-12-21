import {createApp,h} from 'vue'
import App from './App.vue'
import WorkspaceGate from '../frontend/src/WorkspaceGate.vue'
import {native,vault} from './store.js'
if(native&&import.meta.env.VITE_ACCOUNT_LAB==='1'){
  createApp({render:()=>h(WorkspaceGate,{bridge:data=>vault.workspace(data)},()=>h(App))}).mount('#app')
}else createApp(App).mount('#app')
