import assert from 'node:assert/strict'
import test from 'node:test'
import {execFileSync} from 'node:child_process'
import decode from 'jsqr'
import {validateInvite} from '../syncState.js'

test('Android decoder reads the actual Windows pairing matrix',()=>{
  const text='ZH1|192.168.1.32|38463|'+'a'.repeat(64)+'|'+'b'.repeat(32)
  const matrix=JSON.parse(execFileSync('python',['-c',
    "import sys,json;sys.path.insert(0,'../preview-backend');from qr_local import encode_matrix;print(json.dumps(encode_matrix(sys.argv[1])))",text]))
  const size=(matrix.length+8)*6
  const pixels=new Uint8ClampedArray(size*size*4).fill(255)
  for(let y=0;y<size;y++)for(let x=0;x<size;x++){
    if(matrix[Math.floor(y/6)-4]?.[Math.floor(x/6)-4]){
      const i=(y*size+x)*4
      pixels.fill(0,i,i+3)
    }
  }
  const result=decode(pixels,size,size)
  assert.equal(result?.data,text)
  assert.equal(validateInvite(result.data),'')
  assert.ok(validateInvite('https://example.invalid'))
})
