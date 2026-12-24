# 压测工具

为抢券流程建立压测基线所用的样板：独立压测库、造数、提前登录、每轮重置、指标采集、k6 抢券脚本（[claim-rate.js](k6/claim-rate.js)）和正确性核对。实验假设、结果与结论分析见 [docs/benchmark.md](../docs/benchmark.md) 与文末实测状态。

## 只读复核，不启动服务

在仓库根目录执行 `python3 -B bench/check_baseline.py`，仅需 Python 标准库。预期看到 23 轮通过，任何缺轮、逐券账实不符或未识别的响应都会返回非零状态。脚本只针对已归档的 2026-11-17 矩阵。下面的实测流程会写入专用环境，阅读历史数据无需执行。

## 与开发和测试数据隔离

| 资源 | 压测 | 开发 | 集成测试 |
| --- | --- | --- | --- |
| MySQL 库 | `campuslife_bench` | `campuslife` | `campuslife_test` |
| Redis | DB 2，前缀 `campuslife:bench:` | DB 0 | DB 1 |
| 端口 | 18080 / 管理 18081 | 8080 / 8081 | 随机 |

`run-app.sh` 读取 `.env` 之后再强制设置上述库、Redis 和端口，所以 `.env` 里的开发配置不会把压测流量导到开发库。两个 SQL 文件开头都有库名检查：连接的不是 `campuslife_bench` 时，MySQL 会报 1242 错误并中止脚本。压测账号只存在于压测库里，所以 token 脚本连错到开发应用时，第一次登录就会失败。

## 文件

| 文件 | 作用 |
| --- | --- |
| `run-app.sh` | 用压测配置启动打包好的 jar；可调 `POOL_SIZE`、`HEAP`、`JFR`，额外参数原样传给 Spring |
| `benchctl.py` | `setup` 建库授权 · `seed` 造数 · `reset` 每轮重置 · `verify` 正确性核对 · `status` · `clear-sessions` |
| `prepare_tokens.py` | 通过真实接口登录账号 1..N，按顺序保存 token |
| `run_matrix.py` | 无人值守跑一组实验：按连接池大小启停应用，每个速率单独一轮，自动重置、预热、采样、核对；中断后重跑会跳过已完成的轮次 |
| `report.py` | 把各轮结果汇总成 Markdown 表格，给出每组的最大达标速率，并提醒不可比的情况 |
| `collect.py` | 包住一轮压测命令：前后抓 MySQL 计数器差值和最慢 SQL，压测期间每秒采样，记录环境信息 |
| `sql/seed.sql`、`sql/reset.sql` | 造数和重置用的 SQL |

脚本只用 Python 标准库，以及本机的 `mysql`、`redis-cli`、`lsof`、`ps`。MySQL 操作使用 `~/.config/campuslife-dev/mysql-admin.cnf`（由 `scripts/local-services.py` 生成）；其他环境可以用 `BENCH_MYSQL_DEFAULTS_FILE` 指定一个能建库、能读 `performance_schema` 的账号。Redis 密码从 `.env` 读取。

## 一次性准备

```sh
python3 -B scripts/local-services.py start      # 确认 MySQL 和 Redis 在运行
./mvnw -B -ntp package                          # 生成 target/campuslife-1.1.1.jar
python3 -B bench/benchctl.py setup              # 建 campuslife_bench 并授权给 DB_USER
sh bench/run-app.sh                             # 第一次启动时 Flyway 建表，并写入演示数据
python3 -B bench/benchctl.py seed --users 150000
python3 -B bench/prepare_tokens.py --users 150000
# 拿到 token 后按 Ctrl-C 停掉应用：run_matrix.py 会自己启动应用
```

另装 k6（Homebrew，或官方 release 的单文件二进制，记得校验 SHA256）。

**账号数量**：每个“用户 + 券”组合只能领一次，所以一轮里每个请求都要用一个新用户，每轮开始前领取记录会被清空，账号可以重复使用。一轮计划需要“速率 × 时长”个账号，1600 rps 跑 30 秒是 4.8 万；15 万账号留足了继续加压的余量。constant-arrival-rate 在时长边界可能多出 1～2 次迭代，token 按“速率 × 时长 + 少量余量（如 100）”准备，否则脚本会在最后一刻因账号不足中止。token 不够时 `run_matrix.py` 开跑前就会报错。

**数据布局**：账号 n（从 1 开始）的 id 是 `100000 + n`，手机号是 `170` 加 8 位的 n。`tokens.json` 是一个数组，第 k 个元素（从 0 开始）属于账号 `k + 1`。热点券是 `1001`，分散券是 `2001` 到 `2050`，都挂在在线的 1 号店。

**Redis 容量**：本机 Redis 设置了 `maxmemory 128mb` 和 `noeviction`。实测每个会话约 230 字节，15 万个会话约 34 MB。如果要大幅增加账号数，先估算内存：一旦写满，登录会返回 `AUTH_UNAVAILABLE`。会话有效期设成了 24 小时，过期后先执行 `clear-sessions`，再重新跑 `prepare_tokens.py`。

## 跑实验

**每个速率单独跑一轮**，不要在一次 k6 运行里逐档加压：否则 k6 的汇总只有整轮的 P99，MySQL 差值和最慢 SQL 也会把各档混在一起。

```sh
RUN=$(date -u +%Y%m%dT%H%M%SZ)  # 新名称，避免跳过与历史同名的轮次
# S1 抢购瞬间：5 秒内计划 5000 个请求，库存 1000，必须正好存下 1000 条记录
python3 -B bench/run_matrix.py --name "s1.$RUN" --rates 1000 --duration 5 --stock 1000 --expect-claims 1000 \
  --repeats 3 --env BENCH_MODE=hot -- k6 run bench/k6/claim-rate.js

# S2a 单张热门券 / S2b 分散到 50 张券：先每档跑 1 次找拐点
python3 -B bench/run_matrix.py --name "s2a.$RUN" --rates 100,200,400,800,1200,1600 --stock 1000000 \
  --env BENCH_MODE=hot -- k6 run bench/k6/claim-rate.js
python3 -B bench/run_matrix.py --name "s2b.$RUN" --rates 100,200,400,800,1200,1600 --stock 1000000 \
  --env BENCH_MODE=spread -- k6 run bench/k6/claim-rate.js

# 看结果
python3 -B bench/report.py --name "s2a.$RUN" --name "s2b.$RUN" --out "bench/results/s2-$RUN.md"

# 找到拐点后，换一个名字，只在拐点附近重复 3 次，并比较连接池大小
python3 -B bench/run_matrix.py --name "s2a.knee.$RUN" --rates 800,1200 --pools 8,16,32,64 --repeats 3 --stock 1000000 \
  --env BENCH_MODE=hot -- k6 run bench/k6/claim-rate.js
```

每轮的流程是：重置、预热（默认 100 rps 跑 30 秒，不采样）、再次重置、等待 InnoDB 清理（默认 30 秒）、采样压测、核对数据。所以每轮约 1.5 分钟，脚本开跑时会打印预计总时长。

- **重复方式**：多次重复是把所有速率整体跑几遍，而不是同一速率连跑几次，这样发热之类的缓慢变化不会全落在同一档上。
- **中断后继续**：已完成的轮次会被跳过。按 Ctrl-C 中断后，要先删掉没跑完的那一轮目录，脚本会告诉你是哪个。
- **核对失败会停**：`verify` 不通过时整个矩阵立刻停止，因为这组数字已经没有意义。
- **k6 退出码**：99（阈值未通过）在超过拐点时是正常的，矩阵会继续；其他非零退出码会停止矩阵。
- **`report.py`**：多轮取中位数；达标线默认是 P99 ≤ 200 ms 且错误和丢弃合计占比 ≤ 0.1%，可以用参数改，但要在跑之前定好。除了成功、售罄、重复领取之外的请求都算错误，所以计数器名字写错会立刻显示为大量错误。
- **看 JFR**：加 `--jfr` 会为每次应用启动录一份 `.jfr`。JFR 本身有开销，专门用来找瓶颈，不要拿这种轮次的数字当结果。

需要手动控制时也可以单独跑一轮：`benchctl.py reset`，然后 `collect.py --label <名字> -- k6 run ...`，再 `benchctl.py verify`。这时要自己用 `POOL_SIZE=32 sh bench/run-app.sh` 启动应用。这样的轮次没有 `round.json`，`report.py` 不会统计。`collect.py` 不带 `--` 命令时会一直采样，直到按 Ctrl-C 或收到 `kill`。

### 每轮产出（`bench/results/<UTC 日期>/<label>/`）

| 文件 | 内容 |
| --- | --- |
| `meta.json` | 提交号及是否有未提交改动、启动前 JAR 的 SHA-256 与选取的堆和连接池参数、硬件、系统、电源状态、MySQL 关键变量、Redis 版本和内存、k6 版本 |
| `mysql.json` | `Innodb_row_lock_waits`、`Innodb_row_lock_time`、`Com_commit`、fsync 次数等计数器的本轮差值，以及本轮最慢的 15 条 SQL（按语句模板汇总） |
| `samples.csv` | 每秒一行：Hikari 的 active、pending、超时数、最长获取连接时间，Tomcat 忙线程数，GC 累计时间，MySQL 正在运行的线程数和当前行锁等待数，以及各进程的 CPU 和内存 |
| `k6-summary.json` | 由你的 k6 脚本写出（见下文） |
| `verify.json` | `verify --out` 的输出 |
| `round.json` | `run_matrix.py` 写入的本轮参数：场景名、连接池、速率、第几次重复、库存等 |

日期按 UTC 计算，北京时间早上 8 点前跑的结果会落在前一天的目录里。提交前需核对命令参数与元数据，避免记录凭据。`.jfr`、应用日志和 `.tokens/` 不提交。

## k6 脚本约定

脚本已和真实 k6 跑通：2026-11-17 用 k6 v2.4.0 执行小矩阵（`--rates 50 --duration 5 --warmup 0 --settle 0`），正常领券轮 251/251 成功、售罄轮（库存 100）恰好 100 条入库且 `claim_sold_out` 计数 151，`verify` 与 `report.py` 输出均正常，结果在 `bench/results/2026-11-17/smoke*`。首次跑新场景时仍建议先用小矩阵确认。

- 目标地址是 `http://127.0.0.1:18080`，请求头是 `Authorization: Bearer <token>`。
- 用 `SharedArray` 读取 `bench/.tokens/tokens.json`。第 k 次请求用 `tokens[exec.scenario.iterationInTest]`，保证每个“用户 + 券”只出现一次。
- 从环境变量读配置：`__ENV.BENCH_RATE`（每秒请求数）、`__ENV.BENCH_DURATION_S`（秒）、`__ENV.BENCH_PHASE`（`warmup` 或 `measure`），以及自己用 `--env` 传入的变量，比如 `BENCH_MODE`。预热和正式压测跑的是同一个脚本。
- 在 `handleSummary` 里把汇总写到 `${__ENV.BENCH_OUT}/k6-summary.json`，并在 `options` 里设置 `summaryTrendStats`，要包含 `med`、`p(95)`、`p(99)`，否则 `report.py` 算不出是否达标。
- 按响应体的 `code` 字段累加这些 `Counter`：

| 计数器 | 响应 `code` | 是否必需 |
| --- | --- | --- |
| `claim_success` | `OK` | 必需，`verify` 用它和数据库比对（用别的名字时加 `--k6-metric`） |
| `claim_sold_out` | `SOLD_OUT` | 有售罄场景时必需 |
| `claim_already_claimed` | `ALREADY_CLAIMED` | 有重复领取场景时必需 |

- 可选的 `Trend`：`claim_latency_success` 和 `claim_latency_sold_out`。有的话 `report.py` 会多列出成功和售罄各自的 P99，S1 判断 H5 时要用。
- 如果数据库里的记录数比 k6 统计的成功数多，`verify` 会报告 `committedWithoutClientSuccess`，意思是服务端已经提交，但客户端没收到成功响应。这是值得写进报告的现象，不算数据错误。反过来 k6 统计的比数据库多，就是错误。

新采集器从 run-app.sh 注入的 JVM 属性记录 jarSha256。缺少属性时记为 null，不能据此断言两次构建一致。旧记录包含启动命令，不回填摘要。摘要识别构建产物，不能证明工作区与构建内容一致。重新实验请先提交代码和实验计划，干净构建并使用新场景名。

## 读结果时要注意

- **电源**：`meta.json` 会记录电源状态。务必插电跑，并关掉低电量模式；电池供电或长时间满载降频都会让结果不可比。
- **同机压测**：k6、Java、MySQL、Redis 都跑在同一台机器上，`samples.csv` 里有各进程的 CPU 占用，报告里要写明。`ps` 给出的 CPU 是平滑后的近似值，只适合看趋势。
- **采样本身的开销**：每次采样会启动一次 `mysql` 客户端和一次 `ps`，开销很小，但不是零。
- **本机 MySQL 配置**：`scripts/local-services.py` 生成的配置是 `innodb_buffer_pool_size=128M`、`skip-log-bin`（没有 binlog），`innodb_flush_log_at_trx_commit` 是默认的 1。这些都会影响提交耗时，报告里要写明，不能直接和生产环境类比。
- `mysql.json` 里的 `lockMs` 来自 `SUM_LOCK_TIME`。它是否包含 InnoDB 行锁等待时间，跟 MySQL 版本有关，请自己查文档确认后再解读。

## 清理

```sh
python3 -B bench/benchctl.py reset --stock 0      # 删除压测领取记录
python3 -B bench/benchctl.py clear-sessions       # 删除 Redis DB 2 里的压测会话
```

压测账号和压测券可以一直留在 `campuslife_bench` 里，不影响开发库和测试库。

## 实测状态

2026-11-17 已完成正式压测：S1 抢购瞬间 ×3、S2a/S2b 速率矩阵各 6 档、连接池对比 ×8，共 23 轮全部通过正确性核对。历史报告记录的 H1–H5、达标线、结果表、瓶颈证据与局限见 [docs/benchmark.md](../docs/benchmark.md)；原始证据在 `bench/results/2026-11-17/`，汇总在 `bench/results/s2-summary.md` 与 `s2a-pools-summary.md`。1600 rps 内未观测到拐点；更高压测速率、更大库存或更慢存储下的行为尚未测试。
