const api = require('../../utils/api')

function fmtDate(d) {
  const y = d.getFullYear()
  const m = `${d.getMonth() + 1}`.padStart(2, '0')
  const day = `${d.getDate()}`.padStart(2, '0')
  return `${y}-${m}-${day}`
}

Page({
  data: {
    start: '',
    end: ''
  },

  onLoad() {
    const now = new Date()
    const start = new Date(now.getTime() - 10 * 24 * 3600 * 1000)
    this.setData({ start: fmtDate(start), end: fmtDate(now) })
  },

  onStart(e) { this.setData({ start: e.detail.value }) },
  onEnd(e) { this.setData({ end: e.detail.value }) },

  async runBackfill() {
    if (!this.data.start || !this.data.end) {
      wx.showToast({ title: '请选择日期', icon: 'none' })
      return
    }
    wx.showLoading({ title: '回补中' })
    try {
      const data = await api.backfill(this.data.start, this.data.end)
      wx.hideLoading()
      wx.showModal({
        title: '回补完成',
        content: `区间总数 ${data.total_in_range}，新增入库 ${data.added_to_db}`,
        showCancel: false
      })
    } catch (e) {
      wx.hideLoading()
      wx.showToast({ title: '回补失败', icon: 'none' })
    }
  }
})
