App({
  globalData: { bootstrap: null, patientId: 0, home: null },
  onLaunch() { wx.cloud.init({env: require('./config').env}); const api = require('./utils/api'); api.restore(); }
});
