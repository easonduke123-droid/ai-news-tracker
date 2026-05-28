const api = require('../../utils/api')

Page({
  data: {
    config: null,
    importText: ''
  },

  onLoad() {
    this.loadConfig()
  },

  async loadConfig() {
    wx.showLoading({ title: '加载中' })
    try {
      const data = await api.getConfig()
      this.setData({ config: data.config })
    } catch (e) {
      wx.showToast({ title: '加载失败', icon: 'none' })
    } finally {
      wx.hideLoading()
    }
  },

  updateField(path, value) {
    const cfg = this.data.config
    const keys = path.split('.')
    let cursor = cfg
    for (let i = 0; i < keys.length - 1; i++) {
      cursor = cursor[keys[i]]
    }
    cursor[keys[keys.length - 1]] = value
    this.setData({ config: cfg })
  },

  onVaultInput(e) { this.updateField('obsidian.vault_path', e.detail.value) },
  onDailyInput(e) { this.updateField('obsidian.daily_folder', e.detail.value) },
  onDbInput(e) { this.updateField('obsidian.database_file', e.detail.value) },

  onSourceField(e) {
    const idx = Number(e.currentTarget.dataset.idx)
    const field = e.currentTarget.dataset.field
    const value = e.detail.value
    const cfg = this.data.config
    cfg.sources[idx][field] = value
    this.setData({ config: cfg })
  },

  onSourceActive(e) {
    const idx = Number(e.currentTarget.dataset.idx)
    const cfg = this.data.config
    cfg.sources[idx].active = e.detail.value
    this.setData({ config: cfg })
  },

  addSource() {
    const cfg = this.data.config
    cfg.sources.push({
      platform: 'zhihu',
      author: '',
      member_token: '',
      profile_url: '',
      description: '',
      active: true
    })
    this.setData({ config: cfg })
  },

  removeSource(e) {
    const idx = Number(e.currentTarget.dataset.idx)
    const cfg = this.data.config
    cfg.sources.splice(idx, 1)
    this.setData({ config: cfg })
  },

  onImportInput(e) {
    this.setData({ importText: e.detail.value })
  },

  async importSources() {
    if (!this.data.importText.trim()) {
      wx.showToast({ title: '请输入导入内容', icon: 'none' })
      return
    }
    wx.showLoading({ title: '导入中' })
    try {
      const data = await api.importSources(this.data.importText)
      wx.hideLoading()
      wx.showModal({
        title: '导入完成',
        content: `解析 ${data.parsed} 条，新增 ${data.added} 条，补全 token ${data.resolved} 条。`,
        showCancel: false
      })
      this.setData({ importText: '' })
      this.loadConfig()
    } catch (e) {
      wx.hideLoading()
      wx.showToast({ title: '导入失败', icon: 'none' })
    }
  },

  async resolveTokens() {
    wx.showLoading({ title: '补全中' })
    try {
      const data = await api.resolveTokens()
      wx.hideLoading()
      wx.showModal({
        title: '补全完成',
        content: `新增 ${data.resolved} 条，仍缺失 ${data.unresolved} 条。`,
        showCancel: false
      })
      this.loadConfig()
    } catch (e) {
      wx.hideLoading()
      wx.showToast({ title: '补全失败', icon: 'none' })
    }
  },

  async saveConfig() {
    wx.showLoading({ title: '保存中' })
    try {
      await api.saveConfig(this.data.config)
      wx.hideLoading()
      wx.showToast({ title: '已保存', icon: 'success' })
    } catch (e) {
      wx.hideLoading()
      wx.showToast({ title: '保存失败', icon: 'none' })
    }
  }
})
