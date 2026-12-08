import test from 'node:test'
import assert from 'node:assert/strict'
import { validateInvite, classifySyncError, describeUnpairResult } from '../syncState.js'

test('validateInvite accepts valid ZH1 invite and rejects malformed values', () => {
  const pin = 'a'.repeat(64)
  assert.equal(validateInvite(`ZH1|192.168.31.10|38463|${pin}|one-time-code`), '')
  assert.notEqual(validateInvite(''), '')
  assert.notEqual(validateInvite(`ZH2|192.168.31.10|38463|${pin}|code`), '')
  assert.notEqual(validateInvite(`ZH1|999.1.1.1|38463|${pin}|code`), '')
  assert.notEqual(validateInvite(`ZH1|192.168.31.10|0|${pin}|code`), '')
  assert.notEqual(validateInvite('ZH1|192.168.31.10|38463|shortpin|code'), '')
  assert.notEqual(validateInvite(`ZH1|192.168.31.10|38463|${pin}|`), '')
})

test('classifySyncError distinguishes revocation, protocol mismatch and offline errors', () => {
  const revoked = classifySyncError(new Error('同步授权无效或已在电脑端撤销（HTTP 403）'))
  assert.equal(revoked.revoked, true)
  assert.equal(revoked.offerLocalUnpair, true)

  const protocol = classifySyncError(new Error('同步协议版本不兼容，已拒绝配对'))
  assert.equal(protocol.revoked, false)
  assert.equal(protocol.offerLocalUnpair, false)

  const offline = classifySyncError(new Error('failed to connect to /192.168.1.9'))
  assert.equal(offline.revoked, false)
  assert.equal(offline.offerLocalUnpair, true)
})

test('describeUnpairResult clearly differentiates remote+local vs local-only unpair', () => {
  const both = describeUnpairResult({ unpairMode: 'remote_and_local' })
  const local = describeUnpairResult({ unpairMode: 'local_only' })
  assert.match(both, /撤销电脑端授权/)
  assert.match(local, /仅清除本机配对凭据/)
  assert.match(local, /电脑同步中心/)
})
