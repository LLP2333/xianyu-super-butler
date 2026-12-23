# 部署与排查

README 只保留最短路径，这里放完整细节。

## 目录

- [滑块与人机验证](#滑块与人机验证)
- [部署失败排查](#部署失败排查)
- [使用流程](#使用流程)
- [双域名与迁移](#双域名与迁移)
- [更新](#更新)
- [数据与安全](#数据与安全)

## 滑块与人机验证

闲鱼在账号登录、Token 续期时可能要求人机验证（滑块、人脸）。部署前请先了解现状。

**自动过滑块不保证成功。** 阿里风控会区分浏览器自动化注入的鼠标事件与真实硬件鼠标事件：
真人鼠标在一帧内上报多个高频子事件，而自动化派发的事件每帧只有一个，落点再精确也可能被判定失败。
这是自动化方案的共同限制，不是配置问题。

系统为此做了几层处理：

- 滑块以**有头模式**运行，容器内由 Xvfb 提供虚拟显示（镜像已内置，无需额外配置）。
  无头 Chrome 的 WebGL、字体列表、屏幕参数与有头差异明显，更容易被识别。
- 浏览器内核优先使用 Patchright（Playwright 的反检测分支），消除 `navigator.webdriver` 等自动化标志。
- 拖动轨迹按设计时间轴回放，机器性能不足时自动降采样，避免轨迹被拉长而失真。
- 全局同时只允许一个浏览器实例，避免多账号同时验证互相拖慢。
- 自动验证失败后立即熔断并进入冷却，不会反复重试——继续重试只会延长风控时间。

**自动失败时转人工**：账号页对处于风控状态的账号提供「人工验证」，
会把服务器上的浏览器画面投屏到当前页面，用鼠标拖动即可，无需登录服务器桌面。

**机器配置的影响**：低配设备（J4125、N5105 等）上浏览器帧率不足会进一步降低通过率。
日志出现下面这行说明机器已吃力，可减少同时运行的账号数：

```text
机器性能不足以维持滑动采样率: 丢弃 N/M 个采样点, 最大滞后 XXXms
```

确认虚拟显示与反检测内核已生效：

```bash
docker compose logs xianyu-app | grep -E "Xvfb|Patchright"
```

应看到：

```text
[entrypoint] Xvfb 已就绪 DISPLAY=:99 (1920x1080x24)
【账号】Patchright 启动成功（反检测内核）
```

若出现 `Missing X server or $DISPLAY`，说明虚拟显示未启动（系统会自动回退无头模式，
服务本身不受影响，但滑块通过率下降），请提供容器内 `/tmp/xvfb.log`。

使用 VPN、代理或海外服务器时风控明显收紧，建议使用国内网络环境。

## 部署失败排查

重复部署失败通常不是前端问题，优先按以下顺序检查：

1. **不要部署到 Hugging Face Spaces 等共享托管平台**：项目内置反检测浏览器、验证码处理与
   Telegram 组件，极易被共享平台判定为滥用导致账号被封；海外出口 IP 也会增加闲鱼风控概率。
   推荐本地设备、自有 VPS 或国内服务器（详见 README「如何部署」开头的警告）。
2. **NAS / 低配设备不要本地构建**：CPU 被打满、内存耗尽、构建中途被杀，绝大多数是本机编译导致的。
   改用 `docker compose -f docker-compose.nas.yml up -d` 拉取预构建镜像。
3. **确认版本**：使用 Docker Engine 24+、Docker Compose v2；本地构建至少 4 GB 可用内存，仅拉取镜像 2 GB 即可。
4. **确认 `.env`**：不填也能启动，会使用默认账号 admin / admin123。
5. **确认端口**：`8080` 被占用时，在 `.env` 设置 `WEB_PORT=8081`，然后访问对应端口。
6. **确认目录权限**：容器必须能够写入 `data`、`logs` 和 `backups`。
7. **国内网络用 CN 配置**：`Dockerfile-cn` 已把 apt、pip、npm 和 Chromium 全部指向国内镜像；
   用默认 `Dockerfile` 在国内构建，通常会卡在下载 Chromium 直到超时。
8. **检查健康状态**：运行 `docker compose ps`，健康接口应返回 `healthy`。
9. **查看真实错误**：运行 `docker compose logs --tail=200 xianyu-app`，不要只看浏览器"无法访问"。
10. **清理失败构建缓存**：确认数据已备份后运行 `docker compose build --no-cache xianyu-app`，再重新启动。

常用诊断命令：

```bash
docker compose config
docker compose ps
docker compose logs --tail=200 xianyu-app
curl http://localhost:8080/health
```

## 使用流程

1. 登录后台，在「设置 → 账号与同步 → 修改登录密码」改掉默认管理员密码。
2. 在「账号」页面登录闲鱼账号，等待状态显示「在线」和「监听中」。
3. 在「商品」页面选择账号并同步商品。
4. 在「卡密」页面创建卡券分组并导入库存。
5. 在「自动回复」或「人工智能回复」配置客服策略。
6. 在「自动发货」中为指定商品绑定卡券，或设置账号级、全局关键词规则。
7. 在「订单」和「消息管理」页面核对实际触发结果。
8. 在「通知与日志」中排查过滤、暂停、无规则、发送失败和监听退出。

### 账号状态说明

- `在线 / 离线`：Cookie 和闲鱼连接状态
- `监听中`：后台消息与订单任务正在运行
- `监听异常`：任务意外退出，可重新登录或重新启用账号触发重启
- `已停用`：该账号被手动停用，不会处理消息和订单

仅显示「在线」但没有「监听中」时，请先查看「通知与日志」中的启动错误。

### 发货规则优先级

1. `指定账号 + 指定商品`：按商品 ID 精确发货，优先级最高，关键词可留空。
2. `指定账号 + 关键词`：只匹配该账号下的商品标题、详情或买家消息。
3. `全部账号 + 关键词`：通用兜底规则。

配置路径：`自动发货 → 添加发货规则 → 选择账号 → 选择商品 → 关联卡券`。

### 开放注册

「设置 → 访问与安全」里的「允许用户注册」控制登录页是否出现注册入口；
「注册邮箱验证」控制注册是否必须填邮箱验证码。验证码依赖「邮件服务」里的 SMTP 配置，
未配置 SMTP 时请关闭「注册邮箱验证」，否则用户收不到验证码、无法完成注册。

## 双域名与迁移

以下示例使用预构建镜像和已有的 Caddy。两个域名都指向入口服务器，只对外开放 Web 入口的 TCP 80 和 443。管家可管理宿主机 Docker，公开前务必更换默认密码，关闭不需要的注册入口。

```text
/opt/xianyu/
├── docker-compose.nas.yml          # 部署副本，设置镜像、网络和端口
├── deploy/account-browser/cdp.conf # 宿主机只读挂载的调试配置
├── data/                           # SQLite 数据库及 account_browsers/installation-id
├── backups/                        # 应用备份
└── logs/                           # 运行日志
Docker 命名卷
└── xianyu-browser-…-config         # 当前 Chrome 的 /config 资料
```

在部署副本中将 `8080:8080` 改为 `127.0.0.1:8080:8080`，保持 `ACCOUNT_BROWSER_BIND=127.0.0.1`。从部署目录运行 Compose。在 Linux 上使用独立的 Caddy 项目，入口与管家分别启停。将以下内容保存为 `/opt/caddy/config/sites/xianyu.caddy`，替换示例域名：

```caddyfile
fish.example.com {
    reverse_proxy 127.0.0.1:8080
}

browser.example.com {
    reverse_proxy 127.0.0.1:3000
}
```

已有独立入口时，确认主配置有 `import sites/*.caddy` 且使用主机网络。保留其他站点、证书和原有配置。新建入口时使用以下结构：

```text
/opt/caddy/
├── compose.yml                # 独立运行入口
├── config/Caddyfile           # 内容为 import sites/*.caddy
├── config/sites/xianyu.caddy  # 管家与桌面的域名路由
├── data/                      # 证书及续期状态
└── state/                     # 运行配置
```

```yaml
services:
  caddy:
    image: caddy:2-alpine
    restart: unless-stopped
    network_mode: host
    volumes:
      - ./config:/etc/caddy:ro
      - ./data:/data
      - ./state:/config
```

Caddy 通过宿主机回环端口访问管家和桌面，无需加入浏览器网络。不要转发调试端口。首次启动在 `/opt/caddy` 执行 `docker compose up -d`。已有入口新增或修改路由时执行：

```bash
cd /opt/caddy
docker compose exec -T caddy caddy validate --config /etc/caddy/Caddyfile &&
  docker compose exec -T caddy caddy reload --config /etc/caddy/Caddyfile
```

在[系统配置中填写桌面地址](account-browser.md#本地与外网地址)。管家部署目录中执行 `docker compose -f docker-compose.nas.yml stop` 可停止管家，正常关闭时也会停止账号浏览器。执行 `docker compose -f docker-compose.nas.yml up -d` 恢复。其他站点不受影响。停止共享入口会中断所有站点的 HTTPS 访问。

### 从另一台主机迁入

1. 预先拉取目标架构的管家与 Chrome 镜像，尽量保持版本一致。通过 `docker inspect` 核对当前浏览器挂到 `/config` 的卷名，再用 `docker volume inspect` 记录该卷的标签。不要按时间猜测哪个卷正在使用。
2. 停止源管家，确认 Chrome 已退出。保留源端文件和卷，离线复制部署目录及当前资料卷，保留文件属主和权限。目标端按原名和原标签创建卷并恢复内容。部署 ID、账号归属标签和资料卷必须匹配。
3. 更新宿主机配置路径，核对网络、镜像和端口。检查 SQLite 完整性后启动目标管家，同一账号只运行一套实例。
4. 检查管家 `/health`，再从账号管理打开桌面，验证画面、输入和消息连接。换机后可能需要重新登录。直接访问桌面域名时未授权是预期行为，浏览器未运行时代理可能返回 502。
5. 如需回退，先停目标实例，核对切换后是否有新订单和写入，再决定如何同步数据并恢复源端。不要直接覆盖新数据。

## 更新

预构建镜像（NAS、低配设备）：

```bash
docker compose -f docker-compose.nas.yml pull
docker compose -f docker-compose.nas.yml up -d
```

本地构建：

```bash
git pull
docker compose up -d --build
```

源码运行：`git pull` 后重启 `Start.py`。依赖未变动时无需重装。

### 验证

后端测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
.\.venv\Scripts\python.exe -m compileall -q Start.py XianyuAutoAsync.py app utils tests
```

前端检查：

```powershell
cd frontend
.\node_modules\.bin\tsc.cmd --noEmit
npm run build
```

## 数据与安全

- 不要提交数据库、日志、Cookie、Token、卡密、浏览器状态和本地配置。
- 日志不得输出完整 Cookie、Authorization、签名或模型 API Key。
- 自动发货、发送卡密、删除商品等操作应先用测试账号验证。
- 闲鱼页面和接口可能随平台更新变化，升级后应重新验证登录、消息、商品和订单链路。
- 仍兼容旧版无盐 SHA-256 密码哈希，不建议未经额外防护直接暴露到公网。
- 验证码邮件只经由你自己配置的 SMTP 发送，发不出去直接报错，不会转交第三方接口代发。
- `ADMIN_PASSWORD` 只在首次创建数据库时生效。数据库已存在时改环境变量不会改密码，请在后台改。
