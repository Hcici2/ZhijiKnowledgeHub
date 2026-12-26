import {ref} from 'vue'
import palette from './styles/tokens.css?inline'
import atoms from './styles/base.css?inline'
import bridge from './styles/integration.css?inline'

const root=document.documentElement
const pref=(key:string)=>{try{return localStorage.getItem(key)}catch{return null}}
export const useV2=(new URLSearchParams(location.search).get('ui') || pref('zh-interface'))!=='classic'
export const dark=ref(pref('zh-tone')==='dark')
if(useV2){
  root.dataset.theme=dark.value?'dark':'light'
  root.classList.add('v2')
  const css=document.createElement('style')
  css.textContent=[palette,atoms,bridge].join('\n')
  document.head.append(css)
}
export function switchTone(){
  dark.value=!dark.value
  root.dataset.theme=dark.value?'dark':'light'
  try{localStorage.setItem('zh-tone',root.dataset.theme)}catch{/* temporary */}
}
export function switchUI(){
  const target=useV2?'classic':'v2'
  const url=new URL(location.href)
  url.searchParams.set('ui',target)
  try{localStorage.setItem('zh-interface',target)}catch{/* URL still works */}
  location.replace(url)
}
