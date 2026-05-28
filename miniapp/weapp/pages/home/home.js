const api = require('../../utils/api')

Page({
  data: {
    status: null,
    loading: false,
    baseUrl: '',
    apiKey: ''
  },

  onLoad() {
    const app = getApp()
    this.setData({
      baseUrl: app.globalData.baseUrl,
      apiKey: app.globalData.apiKey
    })
    this.refresh()
  },

  onBaseUrlInput(e) {
    this.setData({ baseUrl: e.detail.value })
  },

  onApiKeyInput(e) {
    this.setData({ apiKey: e.detail.value })
  },

  saveConn() {
    const app = getApp()
    app.globalData.baseUrl = this.data.baseUrl.trim()
    app.globalData.apiKey = this.data.apiKey.trim()
    wx.showToast({ title: '连接配置已保存', icon: 'success' })
  },

  async refresh() {
    this.setData({ loading: true })
    try {
      const data = await api.getStatus()
      this.setData({ status: data })
    } catch (e) {
      wx.showToast({ title: '获取状态失败', icon: 'none' })
    } finally {
      this.setData({ loading: false })
    }
  },

  async runNow() {
    wx.showLoading({ title: '执行中' })
    try {
      const data = await api.runOnce(true)
      wx.hideLoading()
      wx.showModal({
        title: '扫描完成',
        content: `新增 ${data.result.new_count} 条，覆盖 ${data.result.author_count} 位作者。`,
        showCancel: false
      })
      this.refresh()
    } catch (e) {
      wx.hideLoading()
      wx.showToast({ title: '执行失败', icon: 'none' })
    }
  },

  goSources() {
    wx.navigateTo({ url: '/pages/sources/sources' })
  },

  goBackfill() {
    wx.navigateTo({ url: '/pages/backfill/backfill' })
  }
})
