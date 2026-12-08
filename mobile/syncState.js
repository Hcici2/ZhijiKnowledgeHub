export function validateInvite(raw) {
  const parts = String(raw || '').trim().split('|')
  if (parts.length !== 5 || parts[0] !== 'ZH1') return '请粘贴电脑显示的 ZH1 开头完整配对串。'
  const [, host, portText, pin, code] = parts
  const port = Number(portText)
  if (!/^(\d{1,3}\.){3}\d{1,3}$/.test(host) || host.split('.').some(n => Number(n) > 255)) {
    return '配对串中的局域网 IPv4 地址无效。'
  }
  if (!Number.isInteger(port) || port < 1 || port > 65535) return '配对串中的端口无效。'
  if (!/^[0-9a-f]{64}$/.test(pin)) return '配对串中的证书指纹格式无效。'
  if (!code) return '配对串缺少一次性配对码。'
  return ''
}

export function classifySyncError(error) {
  const text = String(error?.message || error || '')
  if (text.includes('403') || text.includes('撤销') || text.includes('授权无效')) {
    return {
      revoked: true,
      offerLocalUnpair: true,
      message: text || '同步授权已在电脑端撤销，可点击“仅解除本机配对”清理旧凭据。'
    }
  }
  if (text.includes('协议')) {
    return {
      revoked: false,
      offerLocalUnpair: false,
      message: text
    }
  }
  return {
    revoked: false,
    offerLocalUnpair: true,
    message: text || '连接失败，请检查同一 Wi-Fi 和电脑同步窗口，再重试。'
  }
}

export function describeUnpairResult(result) {
  if (result?.unpairMode === 'remote_and_local') {
    return '已撤销电脑端授权并清除本机配对凭据（本地资料已保留）。'
  }
  if (result?.unpairMode === 'local_only') {
    return '已仅清除本机配对凭据（本地资料已保留）。若电脑端仍保留该设备，请在电脑同步中心手动撤销授权。'
  }
  return '已更新配对状态。'
}
