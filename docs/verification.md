# 验证记录与覆盖范围

## 先核对版本，再读数字

| 证据 | 可以核实什么 | 边界 |
| --- | --- | --- |
| [PR #2](https://github.com/yewe-li/CampusLife/pull/2) · [CI](https://github.com/yewe-li/CampusLife/actions/runs/51644868622) | 14 个业务操作的 OpenAPI 访问声明，5 个公开、9 个 Bearer | 声明检查不执行授权。实际发券权限见 [VoucherIT](../src/test/java/com/campuslife/voucher/VoucherIT.java)。 |
| [PR #5](https://github.com/yewe-li/CampusLife/pull/5) · [CI](https://github.com/yewe-li/CampusLife/actions/runs/51644901847) | 70 项单测、44 项集成测试、12 个浏览器场景。新增 3 组最后一张券对照与 1 组迟到回填 | 固定先后顺序，不能估计线上发生概率或锁等待时间。 |
| [PR #6](https://github.com/yewe-li/CampusLife/pull/6) · [离线复算](benchmark.md) | 核对历史 23 轮请求计数和逐券库存 | 未重跑 k6，2026 年 11 月的数据不代表当前版本性能。 |

两套冒烟检查共用 [API 访问清单](../scripts/api-access.json)。浏览器场景同时核对新增和缺失操作、OpenAPI 版本。独立的 HTTP 冒烟脚本会写入演示数据，不属于上述浏览器运行。

后续结果见 [Actions](https://github.com/yewe-li/CampusLife/actions/workflows/verify.yml) 中对应提交的运行摘要。历史 JSON 原样保存在 [evidence](evidence)。下方 68/38、70/40 等数字只对应小节注明的版本。报告缺失时先看失败步骤，不能将未运行的检查视为通过。

### 一次实际的 CI 故障

2026-12-14 的 [构建 #2](https://github.com/yewe-li/CampusLife/actions/runs/49234978547/job/151467570540#step:5:11) 在 Wrapper 下载 Maven 3.9.16 时失败，尚未运行 Java 测试。[02af506](https://github.com/yewe-li/CampusLife/commit/02af50635e15cd33795a89be4a2c93288b6afd32) 将 CI 改为使用运行器中的 Maven，随后 [main](https://github.com/yewe-li/CampusLife/actions/runs/49235210825) 和 [v1.1.0 标签](https://github.com/yewe-li/CampusLife/actions/runs/49235566166) 均通过。日志能定位下载失败，不能确认具体网络原因。本地和 Docker 构建仍可使用 Wrapper。


## 2026-12-14 · v1.1.0 发布前验证

- 在独立的 MySQL 8.4 和 Redis 实例上执行 `./mvnw -B -ntp -Pintegration verify`，70 项单元测试、40 项集成测试通过，无失败或跳过。随后执行 `PLAYWRIGHT_CHANNEL=chrome npm run test:e2e`，12 个浏览器场景通过。浏览器套件使用 [独立测试数据](../src/test/resources/reset.sql)，包含 3 家在线店铺。
- 使用 Colima 和隔离的 Compose 项目，忽略本机 `.env` 进行默认配置构建。MySQL、Redis 健康，应用的 `/actuator/health` 返回 `UP`。新建演示库首页显示 18 家店。宿主机映射为 `127.0.0.1:8080` 和 `127.0.0.1:8081`。
- 浏览器实测搜索“拿铁”返回 2 家，限定东校区后只剩课间咖啡。学生登录、领券、打开个人券包、切换东校区商户并核销成功，再次核销返回 409。
- [23 轮抢券压测](benchmark.md) 于 2026-11-17 执行，本次核对了原始结果，未重跑压测。下文和 `docs/evidence/` 中的早期结果保留其原执行日期。

## 2026-11-17 ～ 2026-11-18：续写、压测工具链与容器链路

同一台 macOS / Apple Silicon 机器。k6 v2.4.0（官方二进制，SHA-256 校验后安装）；容器侧为 Colima 0.10.3 + Lima 2.3.0 虚拟机（4 CPU / 6 GB），docker CLI 29.10.0、compose v5.7.2，VM 内 dockerd 29.5.2。

**k6 小矩阵冒烟（非正式压测）**：`run_matrix.py --rates 50 --duration 5 --warmup 0 --settle 0`，真实 `claim-rate.js` 两轮均通过：

- 正常领券轮（库存 1000）：251/251 成功，P99 9.5 ms，`verify` 库存差值与记录数一致，无重复对。
- 售罄轮（库存 100，`--expect-claims 100`）：恰好 100 条入库、151 次 `SOLD_OUT`，k6 计数与数据库一致。
- `report.py` 正常生成 Markdown 汇总，结果在 `bench/results/2026-11-17/smoke*`。50 rps 远低于拐点，不构成吞吐结论；正式压测结果见下文与 [docs/benchmark.md](benchmark.md)。

**容器链路首次实机验证**：`docker compose up --build` 构建成功，MySQL 8.4 / Redis 8 / 应用三容器启动，Flyway 应用 4 个迁移至 v902。10 项业务检查全部通过：用户登录、店铺券列表、领券、重复领取 409、我的券、商户核销、重复核销 409、跨商户 403、公开筛选、会话身份；宿主机可访问 8081 健康检查。验证码 60 秒冷却限流在重复申请时按设计返回 429。

实测发现并修复三个问题（均保持最小改动）：

1. 构建镜像缺 `unzip`：mvnw 会改下 tar.gz，与固定的 zip SHA-256 不符导致校验失败；Dockerfile 构建阶段安装 unzip。
2. 管理端口绑定写死 127.0.0.1，容器内宿主机无法访问 8081；改为 `${MANAGEMENT_ADDRESS:127.0.0.1}`，compose 设为 0.0.0.0，本机默认行为不变。
3. compose 健康检查中 `$MYSQL_ROOT_PASSWORD` 被 compose 提前插值为空；改为 `$$` 转义，由容器内 shell 求值。

因本机 MySQL/Redis 已占用 3306/6379，验证时用临时 override 将宿主端口映射为 13306/16379，仓库 compose 文件未改端口。容器使用 dev profile 与虚构演示数据；同机虚拟机结果不作为生产部署或吞吐依据。验证后已 `docker compose down` 并停止 Colima。

**历史压测。** 23 轮均通过对账。单热点券、池 16、1600 RPS 档的 P99 约 2.3 ms，100 RPS 档约 5.8 ms。未观测到容量拐点，也不能用每秒采样排除短暂排队。原始记录、预测与局限见[实验报告](benchmark.md)。

**2026-11-18 代码审查收口时的全量回归**：修复 `bench/run_matrix.py` 边界 token 余量校验、移除 `claim-rate.js` 外网 CDN 依赖并校准报告表述后，在本机真实 MySQL 8.4 + Redis 环境下重新运行完整后端与浏览器回归：

- **`sh scripts/dev.sh test`**：**70 项单元测试 + 40 项真实服务集成测试全部通过**（含店铺详情并发缓存 Singleflight 合并测试、过期券 `EXPIRED` 状态展示测试、`POST /api/merchant/shops/{shopId}/vouchers` 发布活动权限与事务测试；0 失败、0 跳过）；JaCoCo 主代码行覆盖 **472/511 = 92.37%**，分支覆盖 **182/220 = 82.73%**。
- **`PLAYWRIGHT_CHANNEL=chrome npm run test:e2e`**：**12/12 个浏览器端到端场景全部通过**（含 OpenAPI 8 个受保护接口鉴权声明检查、权限隔离、响应注入与退出竞态检查）。

## 2026-10-03 历史基线验证

macOS / Apple Silicon arm64，Temurin Java 21.0.12.1，Maven 3.9.16，MySQL 8.4.11，Redis 8.10.2，Spring Boot 3.5.16。数据库与 Redis 复用用户级安装，未使用 H2 或内存 Map 替代主业务存储。

加载本地连接环境变量后执行 `./mvnw -B -ntp clean -Pintegration verify`，最终 **BUILD SUCCESS：68 项单元测试、38 项集成测试，无失败、错误或跳过**。先清理构建目录，避免旧报告与覆盖率混入结果。

| 测试组 | 数量 | 主要内容 |
| --- | ---: | --- |
| AuthServiceTest | 13 | 模拟码、会话、环境门禁与 Redis 异常 |
| ShopServiceTest + ShopCacheTest | 13 | 筛选、商户权限、私有店铺查询与缓存失败路径 |
| VoucherServiceTest + VoucherClaimTransactionTest | 11 | 领取边界、重复领取、事务异常分类 |
| VoucherRedemptionServiceTest | 9 | 核销权限、状态、锁后读取时钟、异常与日志脱敏 |
| TestInfrastructureGuardTest | 22 | Flyway 前阻止误连开发库或错误 Redis 命名空间 |
| AuthIT | 8 | 真实 HTTP、验证码原子消费、会话到期与注销隔离 |
| ShopIT | 9 | 筛选、越权、乐观更新、缓存 TTL 与失效 |
| MerchantShopIT | 6 | 本商户全部状态店铺、归属权限、下线后重新上线 |
| VoucherIT | 5 | 多用户竞争、重复提交、数据库故障回滚、个人数据隔离 |
| VoucherRedemptionIT | 10 | 核销权限、微秒边界、并发、历史权益、回滚与表约束 |

关键实际断言：

- 64 个已登录用户、32 个请求线程争抢 20 张券：20 次成功、44 次 `SOLD_OUT`，库存 0，领取记录 20 条且用户、核销码各不重复。
- 同一用户 32 个并发领取请求：1 次成功、31 次 `ALREADY_CLAIMED`，库存只减 1。
- 同一核销码 32 个并发请求：1 次成功、31 次 `ALREADY_REDEEMED`，只发生一次状态变更，核销不再扣库存。
- 真实 MySQL 触发器分别强制领取插入和核销更新失败：接口 503，事务回滚；移除测试触发器后重试成功。
- 核销期限前 1 微秒可用，等于期限及期限后 1 微秒均拒绝。IT 使用固定时钟和真实 `DATETIME(6)`；锁后读时钟由单元测试调用顺序验证，未执行真实时钟跨界的锁等待实验。
- 商户只能管理自己的店铺；其他商户不能核销，普通用户没有商户权限。店铺下线或活动关闭不撤销仍在期限内的已领权益。
- 同版本两个店铺更新：一个成功、一个 409。个人券查询不能通过额外 userId 越权；公开接口不返回个人核销码。

这些结论针对已执行样本，不能推出生产吞吐、无限并发正确性或用户规模。

证据：[测试清单、源码 SHA-256 与覆盖率](evidence/maven-verify.json)。主代码行覆盖 **413/445 = 92.81%**，分支覆盖 **191/242 = 78.93%**，由本轮单元与集成测试共同产生，不代表不存在遗漏缺陷。源码摘要覆盖 `pom.xml` 与 `src/` 全部文件。

原始报告在 `target/surefire-reports/`、`target/failsafe-reports/`、`target/site/jacoco/`，完整日志在 `work/logs/campuslife/verify-final-20261003.log`；这些原始产物不提交 Git。

### 当时的真实浏览器流程

Playwright 1.62.1，独立 Chrome 154.0.8037.92 无头实例，桌面视口 1440×1080。复用已安装浏览器程序，新建隔离上下文，不读取日常浏览器资料或其他标签页。Python 驱动临时启动 `BrowserTestApplication`，只使用受保护的专用测试库与 Redis 测试命名空间。

**12 个命名场景全部通过：**

1. 预算 18.00 包含均价 18 元的咖啡店，17.99 排除。
2. 页面申请模拟码、登录、领券，并在个人列表看到记录。
3. 重复领取得到 409，退出后清除私有内容，再登录仍能查询原记录。
4. 商户看到自己两家店，包含下线店；上线后出现在公开列表，恢复下线后隐藏。
5. 其他商户打开店铺管理得到 403，不显示编辑表单。
6. 其他商户核销被拒绝，页面不显示成功回执。
7. 本店商户核销成功，再次提交得到 409。
8. 学生刷新后看到“已核销”和核销时间。
9. 注入 503 响应后保留登录状态，恢复请求后可以继续查看记录。
10. 注入 401 后清除会话及已显示的个人券。
11. 延迟已授权的商户列表响应，退出后再放行，旧响应不能重新填入私有内容。
12. OpenAPI 中 8 个受保护操作均声明 Bearer 认证。

除明确标出的响应注入与延迟外，业务操作使用真实页面、HTTP、MySQL 和 Redis。503/401 浏览器注入验证界面状态处理，不等于停掉真实 Redis 的故障演练。未覆盖所有视口、浏览器和辅助功能场景。

证据：[脱敏浏览器报告](evidence/browser-tests.json)；截图：[发现好店](images/discover.png)、[商户工作台](images/merchant.png)。截图已逐张检查，没有测试凭据或个人核销码。原始产物在 `target/browser-tests/`；测试结束已关闭自建浏览器和 Java 进程，共享 MySQL/Redis 服务保留。

### 当时的干净源码与发布准备

从公开文件建立临时副本，不复制 `.env`、`target`、本机工作记录或 `node_modules`，并移除进程中的数据库凭据变量。执行 `./mvnw -B -ntp package`：**68 项单元测试通过，可执行 JAR 打包成功**。副本中的 `pom.xml` 与 `src/` 摘要和完整验证版本一致。此验证复用了用户 Maven 依赖缓存，不等于首次空缓存下载或 Windows 构建验证。

Maven Wrapper 固定 3.9.16，已实际下载、按配置校验并运行。证据：[干净构建记录](evidence/clean-build.json)。临时副本在核对后清理，构建日志保留。

文档使用相对路径，VS Code 使用 `${workspaceFolder}`；`.env`、本机工作记录、构建产物、日志和 npm 依赖被忽略。公开候选文件已检查本机凭据值、个人路径及本地链接，未发现凭据泄露；这不替代未来提交前的检查。

2026-10-03 已推送到 [yewe-li/CampusLife](https://github.com/yewe-li/CampusLife)，首次发布时为私有，后来已公开。首次 [GitHub Actions](https://github.com/yewe-li/CampusLife/actions/runs/37134329039) **完成且全部通过：68 项单元测试、38 项真实服务集成测试、12 个浏览器场景**。远端使用 Ubuntu runner、Java 21、MySQL 8.4 / Redis 8 服务容器和 Playwright Chromium，成功上传测试报告。见 [脱敏远端验证记录](evidence/github-ci.json)。

这次 CI 对应首次代码提交 `dc6482be48ac81ebfaffdd90397adf192070862a`，与上述本地验证的源码摘要一致。后续文档提交只补充发布与验证记录。本地证据中“GitHub CI not executed”描述的是生成该报告时的状态，远端结果单独记录。没有云部署、真实用户或商业效果数据。

## 历史验证：2026-09-30

当时在 VS Code 的 `CampusLife (dev)` 配置启动应用，业务端口 8080、管理端口 8081，健康检查 `UP`；手动重启后，演示领取记录、库存及登录后查询保持一致。见 [历史持久化记录](evidence/persistence.json)。这不是 2026-10-03 新版本的重新启动记录。

当时 `http-smoke.py` 通过 16 项检查，含静态页、OpenAPI、原有 5 个受保护操作、真实登录/领取/查询/退出，以及缓存预热后 200 次公开详情读取。见 [历史 HTTP 报告](evidence/http-smoke.json)。随后 10 月版浏览器场景检查了 8 个受保护操作。此处只保留当时结果。

旧读取样本使用 Python urllib、16 线程、本机回环和 VS Code 调试模式，P50 14.22 ms、P95 18.88 ms，仅为单次冒烟样本，不能作为生产 QPS、容量上限或优化提升比例。

## 复现与限制

新生成的 Maven、HTTP 冒烟和持久化报告写入 `target/evidence/`，不会覆盖上文引用的历史文件。先清理旧的构建输出或在干净副本跑完整验证，避免混入不同版本的 XML。请在改动源码前生成报告。摘要包含当前 pom.xml 和 src 目录的指纹，不能追溯一次未保存快照的历史运行。

CI 在 Maven 验证通过后生成 `maven-verify.json`，写入运行 ID 和实际检出的 SHA。PR 的 SHA 可能是 GitHub 临时合并提交。浏览器结果单独放在 `browser-tests/results.json`，两份可在对应运行的 test-reports 附件里核对。未完成的步骤可能没有报告。

先按 [运行指南](setup.md) 配置服务和本地连接信息：

```sh
sh scripts/dev.sh test
python3 -B scripts/verification-report.py
# 可选浏览器依赖仅需安装一次；详见运行指南
npm ci
# 已安装 Google Chrome 时：
PLAYWRIGHT_CHANNEL=chrome npm run test:e2e
```

集成和浏览器测试都会重置专用 `campuslife_test` 与 Redis DB 1 的 `campuslife:test:` 前缀，不要并行执行或在测试位置保存有价值的数据。保护逻辑在 Flyway 前检查连接目标。

本轮没有停止共享 Redis 进行服务级故障演练，也没有做生产负载、真实短信、支付或云部署验证。Flyway 11.7.2 对 MySQL 8.4 有超出其已测试范围的提示；本机迁移与测试通过不等于官方认证。已有 V900 开发库不可直接切换 prod profile 复用。
