import assert from 'node:assert/strict'
import {execFileSync} from 'node:child_process'
import {test} from 'node:test'
import decode from 'jsqr'
import {buildSafeQrDataUrl} from '../../frontend/src/sync.ts'
import {validateInvite} from '../syncState.js'

function svgCases(cases) {
  const program = [
    'import json,sys',
    'from qr_local import render_svg',
    'for args in json.load(sys.stdin):',
    '    try: print(json.dumps(render_svg(**args)))',
    '    except ValueError: print("null")'
  ].join('\n')
  const out=execFileSync('python',['-B','-X','utf8','-c',program],{
    cwd:new URL('../../preview-backend/',import.meta.url),
    input:JSON.stringify(cases),encoding:'utf8',maxBuffer:4*1024*1024
  })
  return out.trim().split('\n').map(row=>JSON.parse(row))
}

// Rasterize the actual SVG rectangles at CSS pixel centers with crisp edges.
// The independent decoder is the same one used by the Android camera workflow.
function readSvg(svg,pixels) {
  const url=buildSafeQrDataUrl(svg)
  assert.ok(url.startsWith('data:image/svg+xml;'))
  assert.equal(decodeURIComponent(url.slice(url.indexOf(',')+1)),svg)
  const dim=Number(svg.match(/viewBox="0 0 (\d+) \d+"/)[1])
  const rgb=Array.from(Buffer.from(svg.match(/<g fill="#(\w+)">/)[1],'hex'))
  const size=pixels||dim, image=new Uint8ClampedArray(size*size*4).fill(255)
  const edge=n=>Math.ceil(n*size/dim-0.5)
  for(const r of svg.matchAll(/<rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)"\/>/g)) {
    const [x,y,w,h]=r.slice(1).map(Number)
    for(let j=edge(y);j<edge(y+h);j++)for(let i=edge(x);i<edge(x+w);i++)image.set(rgb,4*(j*size+i))
  }
  return decode(image,size,size)
}

test('versions 1–10 at capacity and on each version transition decode byte for byte',()=>{
  const cases=[]
  const maximum=[14,26,42,62,84,106,122,152,180,213]
  maximum.forEach((limit,i)=>{
    for(const n of [(maximum[i-1]||0)+1,limit])cases.push({text:'f'.repeat(n),version:i+1})
  })
  const svg=svgCases(cases.map(({text})=>({text})))
  cases.forEach(({text,version},i)=>{
    const result=readSvg(svg[i])
    assert.equal(result?.version,version,'payload bytes '+text.length)
    assert.equal(result?.data,text)
  })
})

test('normal and long local invites at 162 CSS px, 1.5×, 2× and 3×',()=>{
  const texts=['10.0.0.2','192.168.100.230'].map(host=>
    ['ZH1',host,'38463','0123456789abcdef'.repeat(4),'Aa1-_xYz'.repeat(4)].join('|'))
  const svg=svgCases(texts.map(text=>({text})))
  for(const [i,text] of texts.entries())for(const size of [162,243,324,486]) {
    const result=readSvg(svg[i],size)
    assert.equal(result?.data,text,'rendered at '+size)
    assert.equal(validateInvite(result.data),'')
  }
})

test('UTF-8 names round-trip locally and cannot be mistaken for valid ZH1 payloads',()=>{
  // Device name is supplied separately by /pair. It is not an invitation field.
  const names=['知己·书房平板','小王的青春版 / 学习 📚','名'.repeat(71),'https://example.invalid']
  const svg=svgCases(names.map(text=>({text})))
  names.forEach((text,i)=>{
    assert.equal(readSvg(svg[i])?.data,text)
    assert.ok(validateInvite(text))
  })
})

test('reject empty and over-capacity UTF-8, unusable dimensions and invalid fill values',()=>{
  const invalid=[{text:'a'.repeat(214)},{text:'名'.repeat(72)},{text:''},{text:'  '},{text:null},
    {text:'测试',module_size:0},{text:'测试',border:-1},{text:'测试',dark:'x" y="1'}]
  assert.deepEqual(svgCases(invalid).map(s=>s===null),invalid.map(()=>true))
})
