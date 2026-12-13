# 云栖口腔 · 诊疗协同

口腔连锁门诊课程系统。Python 3.12+、FastAPI、SQLite（WAL）、Vue 3、TypeScript、Vite。前端产物位于 `web/build`，运行时不依赖 Node。

Windows 双击 `启动系统.cmd`；Linux 使用 `bash 启动系统.sh`。本机默认端口为 8100。中文使用说明和演示账号位于本目录。

## 开发与验证

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock.txt
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m pytest -q
.venv/bin/python run.py
```

金额用整数分、数量用千分单位表示。写操作在 `BEGIN IMMEDIATE` 内重新验证权限、乐观版本和业务约束，带独立请求键。临床记录、账单版本、资金分配与审计追加保存。资源冲突涵盖医生、患者、诊室以及跨店移动和诊间准备。

`SUITE_DATABASE` 指定 SQLite 数据库文件路径，`SUITE_PORT`、`SUITE_HOST` 调整监听。`SUITE_DEMO=1` 是本地演示默认值。本地首次启动会建立独立的课程演示库。公网演示网站已部署到微信云托管。

备份使用 SQLite backup API 与附件摘要，停机切换工具为 `restore_data.py`，并保留原数据及切换记录。自动备份只在服务运行期间执行。

用例和业务规则见 `docs`，业务、权限与数据恢复的回归测试见 `tests`。人工支付/通知凭据不等于已对接外部网关，患者档案导入不等于已完成旧账迁移。

## 网页与微信患者端

公网首页点击“选择演示身份”，可进入患者、接待、医生、财务或管理员工作台。[打开课程演示网站](https://yunqi-dental-350210-13-1535668150.sh.run.tcloudbase.com/)

微信小程序名为“云栖777”。截至 2026 年 11 月 29 日，公众平台显示线上版本为 1.0.1；同日上传的开发版 1.0.2 修正了预约日期、时段及首页快捷入口在窄屏上的布局。用微信扫描[正式版小程序码](../../01-课程验收/云栖777小程序码.png)进入患者端。患者选择时段并提交后，由接待在网页工作台确认，患者可回到“我的预约”查看预约状态。

## 导入患者小程序

用微信开发者工具导入本目录下的 `miniprogram/`，项目入口与 AppID 已写在 `project.config.json` 中。此目录对应上传的 1.0.2 源码，通过 `wx.cloud.callContainer` 连接门诊云服务。通过正式版小程序码进入后，患者端会与公网工作台读写同一份演示数据。

## 云托管实现

`deploy/cloudbase/docstore/` 包含云托管入口和数据存储逻辑，`relay/` 是配套的云函数。部署到独立环境时需自行配置云服务名、存储服务地址以及服务端环境变量。要检查容器打包内容，可在本目录运行以下命令。

```bash
python deploy/cloudbase/docstore/package.py yunqi-cloudbase.zip
```
