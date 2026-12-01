import assert from 'node:assert/strict'
import test from 'node:test'
import { documentBlocks } from '../src/documentBlocks.ts'

test('groups paragraphs, ordered lists, tasks and quotes while preserving source heading offsets', () => {
  const source = '首行\r\n次行\r\n\r\n### 复盘\n9. 九\n12. 十二\n- [x] 做完\n> 一\n> 二'
  assert.deepEqual(documentBlocks(source), [
    {kind:'paragraph', text:'首行\n次行'}, {kind:'heading', level:3, anchor:source.indexOf('###'), text:'复盘'},
    {kind:'ol', items:[{text:'九', number:9},{text:'十二', number:12}]},
    {kind:'ul', items:[{text:'做完', checked:true}]}, {kind:'quote', text:'一\n二'}
  ])
})
test('fences preserve blank lines and markup literally even without a closing delimiter', () => {
  assert.deepEqual(documentBlocks('~~~html\n# 正文\n\n<script>\n~~~\n~~~\n最后'), [
    {kind:'code', text:'# 正文\n\n<script>'},{kind:'code', text:'最后'}
  ])
})
test('allows attachment images and treats unsupported image URLs as text', () => {
  assert.equal(documentBlocks('![图](/api/attachments/abc/file)')[0].kind,'image')
  for (const line of ['<img onerror=x>', '![图](javascript:123)', '![图](file:///c:/note)']) {
    assert.deepEqual(documentBlocks(line),[{kind:'paragraph',text:line}])
  }
})

test('requires consent for remote images and preserves malformed or unsafe references', () => {
  for (const protocol of ['http','https']) {
    const src = protocol + '://images.example/photo.png'
    assert.deepEqual(documentBlocks('![照片](' + src + ')'), [{kind:'image', src, alt:'照片', external:true}])
  }
  assert.equal(documentBlocks('![图](/api/attachments/abc/file)')[0].external,false)
  for (const src of ['//tracker.example/x','data:text/html,hello','https://user:pw@example.org/a']) {
    const text = '![图](' + src + ')'
    assert.deepEqual(documentBlocks(text), [{kind:'paragraph',text}])
  }
})