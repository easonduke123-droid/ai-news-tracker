const app = getApp()

function request(method, path, data = {}) {
  return new Promise((resolve, reject) => {
    wx.request({
      url: `${app.globalData.baseUrl}${path}`,
      method,
      data,
      header: {
        'content-type': 'application/json',
        'X-API-Key': app.globalData.apiKey || ''
      },
      success: (res) => {
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(res.data)
        } else {
          reject(res.data || { error: `HTTP ${res.statusCode}` })
        }
      },
      fail: reject
    })
  })
}

module.exports = {
  getStatus: () => request('GET', '/api/status'),
  getConfig: () => request('GET', '/api/config'),
  saveConfig: (config) => request('POST', '/api/config', config),
  importSources: (text) => request('POST', '/api/sources/import', { text }),
  resolveTokens: () => request('POST', '/api/sources/resolve', {}),
  runOnce: (autoResolve = true) => request('POST', '/api/run-once', { auto_resolve: autoResolve }),
  backfill: (start, end) => request('POST', '/api/backfill', { start, end })
}
