# 压测工具

为抢券流程建立压测基线所用的样板：独立压测库、造数、提前登录、每轮重置、指标采集和正确性核对。**k6 场景脚本、实验假设和结论分析不在这里**，需要自己完成，见文末“需要自己写的部分”。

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
| `collect.py` | 包住一轮压测命令：前后抓 MySQL 计数器差值和最慢 SQL，压测期间每秒采样，记录环境信息 |
| `sql/seed.sql`、`sql/reset.sql` | 造数和重置用的 SQL |

脚本只用 Python 标准库，以及本机的 `mysql`、`redis-cli`、`lsof`、`ps`。MySQL 操作使用 `~/.config/campuslife-dev/mysql-admin.cnf`（由 `scripts/local-services.py` 生成）；其他环境可以用 `BENCH_MYSQL_DEFAULTS_FILE` 指定一个能建库、能读 `performance_schema` 的账号。Redis 密码从 `.env` 读取。

## 一次性准备

```sh
./mvnw -B -ntp package                          # 生成 target/campuslife-1.0.0.jar
python3 -B bench/benchctl.py setup              # 建 campuslife_bench 并授权给 DB_USER
sh bench/run-app.sh                             # 第一次启动时 Flyway 建表，并写入演示数据
python3 -B bench/benchctl.py seed --users 150000
python3 -B bench/prepare_tokens.py --users 150000
```

另装 k6（Homebrew，或官方 release 的单文件二进制，记得校验 SHA256）。

**为什么默认 15 万账号**：每个“用户 + 券”组合只能领一次，所以逐步加压的每个请求都要用一个新用户。按 100、200、400、800、1200、1600 rps 各跑 30 秒，大约需要 13 万个账号。

**数据布局**：账号 n（从 1 开始）的 id 是 `100000 + n`，手机号是 `170` 加 8 位的 n。`tokens.json` 是一个数组，第 k 个元素（从 0 开始）属于账号 `k + 1`。热点券是 `1001`，分散券是 `2001` 到 `2050`，都挂在在线的 1 号店。

**Redis 容量**：本机 Redis 设置了 `maxmemory 128mb` 和 `noeviction`。实测每个会话约 230 字节，15 万个会话约 34 MB。如果要大幅增加账号数，先估算内存：一旦写满，登录会返回 `AUTH_UNAVAILABLE`。会话有效期设成了 24 小时，过期后先执行 `clear-sessions`，再重新跑 `prepare_tokens.py`。

## 每一轮

```sh
python3 -B bench/benchctl.py reset --stock 1000       # S1 用 1000；逐步加压用 1000000
# 等大约 30 秒，让 InnoDB 在后台清理完删除的行
python3 -B bench/collect.py --label s1-pool16-r1 -- k6 run bench/k6/claim-spike.js
python3 -B bench/benchctl.py verify --expect-claims 1000 \
  --k6-summary bench/results/<日期>/s1-pool16-r1/k6-summary.json \
  --out bench/results/<日期>/s1-pool16-r1/verify.json
```

改连接池大小时，要停掉应用后重启，例如 `POOL_SIZE=32 sh bench/run-app.sh`。label 里写清楚变量，比如 `s2a-pool32-r2`。同一个 label 不能重复使用，避免覆盖已有结果。

`collect.py` 不带 `--` 命令时会一直采样，直到按 Ctrl-C 或收到 `kill`，适合在另一个终端里手动跑 k6 的情况。

### 每轮产出（`bench/results/<UTC 日期>/<label>/`）

| 文件 | 内容 |
| --- | --- |
| `meta.json` | 提交号及是否有未提交改动、应用启动命令（含堆大小和连接池参数）、硬件、系统、电源状态、MySQL 关键变量、Redis 版本和内存、k6 版本 |
| `mysql.json` | `Innodb_row_lock_waits`、`Innodb_row_lock_time`、`Com_commit`、fsync 次数等计数器的本轮差值，以及本轮最慢的 15 条 SQL（按语句模板汇总） |
| `samples.csv` | 每秒一行：Hikari 的 active、pending、超时数、最长获取连接时间，Tomcat 忙线程数，GC 累计时间，MySQL 正在运行的线程数和当前行锁等待数，以及各进程的 CPU 和内存 |
| `k6-summary.json` | 由你的 k6 脚本写出（见下文） |
| `verify.json` | `verify --out` 的输出 |

日期按 UTC 计算，北京时间早上 8 点前跑的结果会落在前一天的目录里。结果文件都很小，可以作为证据提交；`.jfr` 文件和 `.tokens/` 不提交。

## k6 脚本约定

- 目标地址是 `http://127.0.0.1:18080`，请求头是 `Authorization: Bearer <token>`。
- 用 `SharedArray` 读取 `bench/.tokens/tokens.json`。第 k 次请求用 `tokens[exec.scenario.iterationInTest]`，保证每个“用户 + 券”只出现一次。
- `collect.py` 会把结果目录通过环境变量 `BENCH_OUT` 传给 k6。在 `handleSummary` 里把汇总写到 `${__ENV.BENCH_OUT}/k6-summary.json`。
- 成功领券的计数器命名为 `claim_success`（`Counter` 类型），`verify --k6-summary` 会读它；用别的名字时加 `--k6-metric`。如果数据库里的记录数比 k6 统计的成功数多，`verify` 会报告 `committedWithoutClientSuccess`，意思是服务端已经提交，但客户端没收到成功响应。这是值得写进报告的现象，不算数据错误。反过来 k6 统计的比数据库多，就是错误。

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

## 需要自己写的部分

- `bench/k6/` 下的场景脚本：S1 抢购瞬间、S2a 单张热门券逐步加压、S2b 分散到 50 张券、S0 读接口
- 压测前写下的 H1 到 H5 预测和达标线
- `docs/benchmark.md`：环境、方法、结果表、瓶颈证据、正确性核对、局限
