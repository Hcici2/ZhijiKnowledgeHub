<script setup lang="ts">
import {ref} from 'vue'
import type {Requester} from '../timer'
const props=defineProps<{request:Requester,busy:boolean}>()
const emit=defineEmits<{working:[value:boolean]}>()
const password=ref(''),confirm=ref(''),message=ref(''),file=ref<HTMLInputElement>()
// Same authenticated envelope as mobile/android/.../SealedBackup.encryptLegacy.
// Payload is the desktop archive, not an Android import. Keep the v1 allocation cap.
const magic=new Uint8Array([90,72,66,75,1]), limit=24*1024*1024, overhead=5+16+12+16
async function transform(recover:boolean){
  if(props.busy)return
  message.value=''
  if(!crypto.subtle){message.value='此环境不能安全处理加密备份。';return}
  if(password.value.length<10 || (!recover && password.value!==confirm.value)){
    message.value='请使用至少 10 位口令，加密时两次输入必须一致。';return
  }
  const selected=file.value?.files?.[0]
  if(recover&&(!selected||selected.size<=overhead||selected.size>limit+overhead)){
    message.value='请选择不超过 24 MiB 加密前大小的电脑备份。';return
  }
  emit('working',true)
  const bytes=new TextEncoder().encode(password.value)
  password.value=confirm.value=''
  try{
    const input=recover?new Uint8Array(await selected!.arrayBuffer()):null
    if(input&&!magic.every((n,i)=>n===input[i]))throw Error()
    const salt=input?input.slice(5,21):crypto.getRandomValues(new Uint8Array(16))
    const iv=input?input.slice(21,33):crypto.getRandomValues(new Uint8Array(12))
    const master=await crypto.subtle.importKey('raw',bytes,'PBKDF2',false,['deriveKey'])
    const key=await crypto.subtle.deriveKey({name:'PBKDF2',salt,iterations:600000,hash:'SHA-256'},master,
      {name:'AES-GCM',length:256},false,[recover?'decrypt':'encrypt'])
    const options={name:'AES-GCM',iv,additionalData:magic,tagLength:128}
    let result:Blob
    if(input){
      const plain=await crypto.subtle.decrypt(options,key,input.subarray(33))
      if(new DataView(plain).getUint32(0)!==0x504b0304)throw Error()
      result=new Blob([plain],{type:'application/zip'})
    }else{
      const r=await props.request('/api/settings/full-backup')
      if(!r.ok)throw Error()
      const size=Number(r.headers.get('content-length'))
      if(!Number.isSafeInteger(size)||size<=0||size>limit){
        await r.body?.cancel()
        message.value='备份超过 24 MiB 或无法核对大小，已停止。没有下载明文。';return
      }
      const raw=await r.arrayBuffer()
      if(raw.byteLength!==size)throw Error()
      const encrypted=await crypto.subtle.encrypt(options,key,raw)
      result=new Blob([magic,salt,iv,encrypted],{type:'application/octet-stream'})
    }
    const a=document.createElement('a')
    a.href=URL.createObjectURL(result)
    a.download=recover?'知己-已解密.zip':'知己-电脑备份.zhbk'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    message.value=recover?'校验通过，已请求下载明文 ZIP。未覆盖资料，请妥善保管。':'已生成加密备份，请确认下载完成并试解密。'
  }catch{
    message.value=recover?'解密失败，请检查口令、文件完整性和格式。':'未生成加密备份，请检查本地服务、附件和存储空间。'
  }finally{
    bytes.fill(0)
    emit('working',false)
  }
}
</script>
<template>
  <details @toggle="!($event.target as HTMLDetailsElement).open && (password='',confirm='')">
    <summary>加密备份与解密</summary>
    <fieldset :disabled="busy">
      <p>适用于 24 MiB 内的电脑完整 ZIP。口令只在本机使用，遗失无法找回。无法直接导入手机。</p>
      <input type="password" class="zh-input" aria-label="备份口令" placeholder="备份口令（至少 10 位）" v-model="password" autocomplete="new-password"/>
      <input type="password" class="zh-input" aria-label="确认备份口令" placeholder="再次输入（仅加密需要）" v-model="confirm" autocomplete="new-password"/>
      <button type="button" class="zh-btn-primary" @click="transform(false)">下载加密备份</button>
      <input type="file" aria-label="选择电脑加密备份" accept=".zhbk" ref="file"/>
      <button type="button" class="zh-btn-soft" @click="transform(true)">验证并解密为 ZIP</button>
      <p role="status">{{message}}</p>
    </fieldset>
  </details>
</template>
<style scoped>
details{margin-block:16px}
summary{cursor:pointer;font-weight:600}
fieldset{display:grid;gap:10px;justify-items:start;max-width:420px;min-width:0;border:none;padding:10px 0}
input{max-width:100%}
</style>
