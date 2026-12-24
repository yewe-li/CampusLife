# CampusLife · Spring Boot 校园抢券实战

[![构建与测试](https://github.com/yewe-li/CampusLife/actions/workflows/verify.yml/badge.svg?branch=main)](https://github.com/yewe-li/CampusLife/actions/workflows/verify.yml)
[快速启动](#在本机运行) · [五分钟演示](docs/walkthrough.md) · [并发测试源码](src/test/java/com/campuslife/voucher/VoucherIT.java) · [23 轮 k6 压测](docs/benchmark.md) · [从零读代码](docs/learning-guide.md)

**64 人抢 20 张券，怎么证明只发出了 20 张？** CampusLife 用 Java 21、Spring Boot 3、MyBatis、MySQL 和 Redis 实现从找店、领券到商户核销的完整流程。你可以在浏览器里走一遍，也可以直接读测试，看数据库里最后留下了什么。

A runnable Spring Boot project for exploring concurrent coupon claims, transaction rollback and one-time redemption with real MySQL and Redis.

![CampusLife 首页，可按店名、商品、校区和预算查找校园周边店铺](docs/images/discover.png)

想先看后端的行为，可以直接打开[最近的验证记录](docs/verification.md)。只想核对历史压测数字，在仓库根目录运行 `python3 -B bench/check_baseline.py` 即可，无需启动应用或连接数据库。

## 在本机运行

安装 Docker 和 Compose 后执行以下命令。首次构建需要下载镜像和 Maven 依赖。

```sh
git clone https://github.com/yewe-li/CampusLife.git
cd CampusLife
docker compose up --build -d
```

等 [健康检查](http://127.0.0.1:8081/actuator/health) 返回 `UP`，打开 [校园首页](http://127.0.0.1:8080/) 或 [Swagger 接口文档](http://127.0.0.1:8080/docs)。用 `docker compose down` 停止容器，数据卷会保留。已有 JDK 21、MySQL 8.4 和 Redis 的读者可按 [本地运行指南](docs/setup.md) 用 Maven 或 VS Code 启动。

### 试一次领券和核销

1. 在首页搜「拿铁」，筛选东校区。预算填 18 元可以找到课间咖啡，改成 17.99 元再筛选就找不到了。
2. 把预算调回 18 元。点「演示登录」，选林同学，获取模拟码并登录。打开课间咖啡，领取「咖啡满20减5」，到「我的优惠券」复制核销码。
3. 退出后切换到东校区商户，在「商户工作台」核销。再次提交同一个码会收到 `409 ALREADY_REDEEMED`。想验证权限，可以在首次核销前先用西校区商户试一次。

<details>
<summary>查看店铺详情、优惠券和商户工作台</summary>

![课间咖啡的菜单和两档优惠](docs/images/offers.png)

![商户查看名下店铺、发布优惠并模拟核销](docs/images/merchant.png)

</details>

全新演示库有 18 家营业店铺、36 个有效优惠活动。54 项商品和服务的名称与参考价由前端展示，关键词搜索仅匹配当前页。校区、类别和人均预算由后端筛选。商户可以修改自有店铺、上下线和发布优惠。重启会保留库存和领取记录。

## 看懂抢券的三个实验

[VoucherIT](src/test/java/com/campuslife/voucher/VoucherIT.java) 通过 HTTP 访问应用，使用真实 MySQL 和 Redis。每个实验都会检查响应和数据库结果。

| 实验 | 如何判断结果正确 | 实现位置 |
| --- | --- | --- |
| 32 个工作线程代表 64 个用户抢 20 张券 | 20 次成功、44 次售罄。库存为 0，20 条记录对应 20 个不同用户 | [库存条件更新](src/main/java/com/campuslife/voucher/VoucherMapper.java) |
| 同一用户并发请求 32 次 | 只成功 1 次，其余 31 次返回已领取。库存从 100 变成 99 | [用户与券的联合唯一约束](src/main/resources/db/migration/V1__business_schema.sql) |
| 扣库存后让 MySQL 拒绝插入领取记录 | 请求失败后库存仍为 100，领取记录为 0。解除故障后可以重新领取 | [独立事务边界](src/main/java/com/campuslife/voucher/VoucherClaimTransaction.java) |

一个容易漏掉的细节是**扣库存失败后为什么还要查一次领取记录**。同一用户的两个请求都可能通过第一次查重。如果第一个请求刚好拿走最后一张，第二个请求等到行锁释放时，库存已经为 0。此时再查一次，才能把「你已经领到」和「别人领完了」区分开。详见 [READ COMMITTED 下的处理](src/main/java/com/campuslife/voucher/VoucherClaimTransaction.java) 和 [事务时序图](docs/architecture.md#领券事务与并发规则)。

### 两个容易被成功响应掩盖的问题

| 问题 | 在独立测试环境里观察到了什么 | 复核 |
| --- | --- | --- |
| 同一人抢最后一张，第二次该提示什么？ | 在两个事务的固定交错中，RC 与 RR 的条件更新都只影响 0 行，二次普通查询却分别看到 1 条、0 条记录。 | [三组 MySQL 对照](src/test/java/com/campuslife/voucher/LastVoucherVisibilityIT.java) |
| 改价提交并删除缓存，旧价还会回来吗？ | 两个服务实例共享 Redis，延迟返回的 18 元旧读在删除后回填。此时商户读是 20 元，公开读仍是 18 元。这个窗口仍然存在。 | [Redis 回填实验](src/test/java/com/campuslife/shop/LateCacheFillIT.java) |

### 一张热点券与 50 张分散券

在 2026 年 11 月的单机对照实验中，目标速率同为 1,600 请求/秒、持续 30 秒。单张热点券的 MySQL 行锁等待计数增加了 694 次，分散到 50 张券时增加了 0 次。两组都达到预设标准，测试范围内没有测到容量上限。这个结果只描述该机器和配置下的观察。

[实验条件与局限](docs/benchmark.md) · [原始记录](bench/results/2026-11-17) · [复现步骤](bench/README.md) · [k6 脚本](bench/k6/claim-rate.js)

## 继续读源码

- [身份与权限](src/main/java/com/campuslife/auth/CurrentUserArgumentResolver.java)　Spring MVC 从 Redis 会话解析用户，商户操作再检查角色和店铺归属。
- [店铺缓存与乐观锁](src/main/java/com/campuslife/shop/ShopService.java)　同一进程合并对同一家店的并发回源请求。修改时校验版本，提交后删除详情缓存。
- [到店核销](src/main/java/com/campuslife/voucher/VoucherRedemptionService.java)　取得行锁后再读时间，核对有效期和商户归属，避免等待期间过期的券被核销。

[架构与取舍](docs/architecture.md) · [设计问答](docs/design-questions.md) · [本地验证记录](docs/verification.md) · [各模块的学习顺序](docs/learning-guide.md)

<details>
<summary>展开 HTTP 接口清单</summary>

业务响应统一为 `{code,message,data,requestId}`；受保护接口使用 `Authorization: Bearer <token>`。金额为分，数据库与 API 时间约定为 UTC。

| 方法与路径 | 用途 / 权限 |
| --- | --- |
| `POST /api/auth/code`、`POST /api/auth/login` | 申请模拟码、登录 |
| `GET /api/auth/me`、`POST /api/auth/logout` | 当前身份、退出 |
| `GET /api/shops`、`GET /api/shops/{id}` | 公开在线店铺列表、详情 |
| `GET /api/merchant/shops`、`GET /api/merchant/shops/{id}` | 本商户在线/下线店铺列表、详情 |
| `PATCH /api/shops/{id}` | 本店商户修改；必填 version |
| `GET /api/shops/{shopId}/vouchers` | 店铺当前可领取活动 |
| `POST /api/merchant/shops/{shopId}/vouchers` | 本店商户发布优惠活动 |
| `POST /api/vouchers/{id}/claims` | 登录后领券，无请求体 |
| `GET /api/me/vouchers` | 查询自己的券 |
| `POST /api/merchant/vouchers/redemptions` | 本店商户核销；请求体为 `{redeemCode}` |

核销成功返回 `REDEEMED` 与 `redeemedAt`，不返回完整核销码或用户身份。过期和重复核销分别返回 409 `VOUCHER_EXPIRED` / `ALREADY_REDEEMED`。接口完整字段及错误响应可在本地 Swagger 查看。

</details>

## 测试与打包

[并发实验分支验证](https://github.com/yewe-li/CampusLife/actions/runs/51644901847)通过 70 项单元测试、44 项集成测试和 12 个浏览器场景。远端结果见 [GitHub Actions](https://github.com/yewe-li/CampusLife/actions/workflows/verify.yml)。

```sh
./mvnw test                    # 单元测试，无需 .env / MySQL / Redis
sh scripts/dev.sh test         # 真实 HTTP / MySQL / Redis 集成验证
./mvnw package                # 单元测试与可执行 JAR 打包
# 可选浏览器检查：先按 docs/setup.md 安装测试依赖和浏览器
npm run test:e2e
```

集成测试会重置专用的 `campuslife_test` 数据库和 Redis DB 1 下的 `campuslife:test:` 前缀。测试保护在 Flyway 前验证连接目标；不要在测试库保存有价值的数据。报告目录为 `target/surefire-reports/`、`target/failsafe-reports/` 和 `target/site/jacoco/`，可执行包为 `target/campuslife-1.1.1.jar`。

可选 Playwright 浏览器检查使用独立测试应用和真实 MySQL/Redis，覆盖页面业务流程；运行方法与清理范围见 [运行指南](docs/setup.md)。不要与 Maven 集成测试并行执行，因为两者使用同一个专用测试库。

## 如何追踪一次改动

- [商户发布接口漏检 #1](https://github.com/yewe-li/CampusLife/issues/1) → [完整访问声明检查 #2](https://github.com/yewe-li/CampusLife/pull/2)
- [并发可见性问题 #3](https://github.com/yewe-li/CampusLife/issues/3) → [两个可重复的实验 #5](https://github.com/yewe-li/CampusLife/pull/5)
- [历史压测如何复算 #4](https://github.com/yewe-li/CampusLife/issues/4) → [逐券对账和构建标识 #6](https://github.com/yewe-li/CampusLife/pull/6)

## 项目边界与来源

演示账号和店铺均为虚构数据。系统使用模拟验证码，核销只记录券的使用状态，不校验实付金额。项目没有接入真实短信、商品库存、支付或退款。请在本地运行演示环境。

项目参考 [黑马点评 / Redis 课程](https://www.bilibili.com/video/BV1cr4y1671t/) 和 [JavaWeb / Tlias](https://www.bilibili.com/video/BV1yGydYEE3H/)，在 AI 协助下实现与验证。项目插画由 AI 生成。更多背景见 [项目思路与设计理由](CampusLife项目思路与设计理由.md)。本仓库尚未声明许可证。

使用中遇到问题，欢迎在 [Issues](https://github.com/yewe-li/CampusLife/issues) 留下运行环境、复现步骤和预期结果。请先去除密码、令牌和核销码。
