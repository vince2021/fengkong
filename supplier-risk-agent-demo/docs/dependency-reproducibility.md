# 依赖可重复性基线

本文记录当前依赖安装合同和锁定决策，避免把一次本机安装结果误认为生产环境的可重复构建证明。

## 当前合同

- 主质量工作流的业务/数据库 job 使用 Python 3.12，并新增 Python 3.12/3.14 runtime matrix 对依赖健康、编译和关键证据/发布合同做交叉验证；后端从 `requirements.txt` 或 `requirements-dev.txt` 安装，客户证据、发布和最终交付 job 只安装运行时依赖，并在执行门禁前运行 `pip check`，测试 job 才安装开发依赖。
- 前端使用 `npm ci`，以 `frontend/package-lock.json` 作为安装输入；不能改用 `npm install` 生成漂移锁文件。
- Python 当前仍使用范围版本（例如 `fastapi>=0.116,<1`、`psycopg[binary]>=3.2,<4`），所以 `pip check` 只能证明当前解析环境内部没有断裂依赖，不能证明跨平台字节级可复现。

## 验收顺序

1. 在目标 Python 版本上安装对应 requirements 文件。
2. 执行 `python -m pip check`，确认已解析依赖没有冲突。
3. 执行后端测试和 `compileall`，再运行 PostgreSQL/浏览器等显式 opt-in 专项。
4. 在前端执行 `npm ci`、`npm audit --omit=dev --audit-level=high`、typecheck、测试和生产构建。
5. 将 Python 版本、平台、解析后的 `pip freeze` 摘要、Node/npm 版本和 lockfile hash 作为构建证据保存；这些信息不能替代客户 OIDC、备份或发布授权证据。

## Python hash lock 决策

目前不直接生成 Python hash lock。锁定前必须先在 Python 3.12/3.14、Linux/macOS 和客户实际架构上验证 `psycopg[binary]`、cryptography、报告生成依赖及 PostgreSQL 客户端兼容性；矩阵未完成前强行锁定可能把本机 wheel 或单一平台约束带入客户 runner。矩阵完成后应生成独立的运行时 constraints/hash 文件，并在 CI 中使用 `--require-hashes` 验证，而不是静默替换现有范围 requirements。

## 边界

依赖扫描通过不表示镜像已经构建、容器已经启动、客户网络可达或客户环境已验收。任何客户 evidence 仍必须来自客户受控 runner，并绑定批准 commit、租户、批次、签名信任目录和执行回执。
