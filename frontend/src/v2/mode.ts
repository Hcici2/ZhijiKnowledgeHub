import {ref} from 'vue'
import palette from './styles/tokens.css?inline'
import atoms from './styles/base.css?inline'
import bridge from './styles/integration.css?inline'

const root=typeof document === "undefined" ? null : document.documentElement
// Shell preferences are independent of the active account storage proxy.
const prefs=(()=>{try{return window.localStorage}catch{return null}})()
const pref=(key:string)=>{try{return prefs?.getItem(key)}catch{return null}}
export const useV2=!!root && (new URLSearchParams(location.search).get('ui') || pref('zh-interface'))!=='classic'
export const dark=ref(pref('zh-tone')==='dark')
if(root && useV2){
  root.dataset.theme=dark.value?'dark':'light'
  root.classList.add('v2')
  const css=document.createElement('style')
  css.textContent=[palette,atoms,bridge].join('\n')
  document.head.append(css)
}
export function switchTone(){
  if(!root)return
  dark.value=!dark.value
  root.dataset.theme=dark.value?'dark':'light'
  try{prefs?.setItem('zh-tone',root.dataset.theme)}catch{/* temporary */}
}
export function switchUI(){
  const target=useV2?'classic':'v2'
  try {
    if(!prefs)throw Error()
    prefs.setItem('zh-interface',target)
    if(location.search)location.replace(location.pathname)
    else location.reload()
  }catch{window.alert('无法保存界面偏好，请检查本机存储。')}
}
