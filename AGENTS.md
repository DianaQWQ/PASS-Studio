# PASS Studio 协作

- 新任务从最新 `origin/main` 开始。先检查现有工作区，保留用户及其他任务的改动，禁止强制重置或强推。
- 组件可并行开发。正式发布前先合入主线并测试，按 README 的“开发与正式发布”使用 `scripts/release_tool.py`。整套包使用 `scripts/bundle_suite.py` 的在线校验模式。
- 本地试编译不加 `--publish`。只有用户要求发版时才正式发布，不绕过版本、提交或校验和检查。
