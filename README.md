# Open Grid Kit

在本机搭一个 **HYPE / USDC 现货网格实验台**。看盘口和 K 线，逐笔核对成交、手续费和盈亏，再把自己的算法接进来做离线验证。Python 3.11+，只用标准库，无需钱包、数据库或前端构建。

**交易策略暂不开源，使用者需自行独立研发。**

[交给智能体搭建](#agent) · [本机启动](#start) · [连接 Hyperliquid](docs/hyperliquid.md) · [训练与验证](docs/lab.md) · [开发说明](CONTRIBUTING.md)

<table>
<tr>
<td width="74%"><img src="docs/images/replay.png" alt="桌面动效回放和左右盘口"></td>
<td width="26%"><img src="docs/images/mobile.png" alt="手机布局的逐笔回放和盘口"></td>
</tr>
</table>

*页面截图都来自离线示例。行情与订单是两套独立的虚构数据，金额仅演示界面与账务，不代表真实收益。*

<a id="agent"></a>
## 交给智能体搭建

在 GitHub 选择 **Code → Download ZIP**，解压后用智能体打开含有本文件的目录。也可以直接克隆仓库。

```sh
git clone https://github.com/damobianyuan0325/open-grid-kit.git
cd open-grid-kit
```

打开项目后，把下面这段发给你的智能体。

> 请按仓库根目录的 AGENTS.md 和 README.md 在本机搭建 Open Grid Kit。确认 Python 版本，运行离线测试，启动看板并实际检查 K 线、成交和动效回放。用新建的空模板跑一次训练与验证流程，并打开本地验证账本。保留我已有的全部文件，不执行来源未知的代码。不连接钱包，不索取密钥，不提交数据。最后给我可点击的本机地址，说明应该改哪个文件、如何重跑、怎么停止。先保持离线。

首次搭建会看到两个不同结果。**虚构账本**包含 39 笔手工构造的成交，用来检查展示和计算。**本地验证账本**从空模板开始，默认 0 笔成交，表示还没有写入自己的交易逻辑。

<a id="start"></a>
## 本机启动

安装 [Python 3.11 或更新版本](https://www.python.org/downloads/)。在解压后的项目根目录打开终端。Windows 可将下文的 `python3` 换成 `py -3`。

```sh
python3 --version
python3 -B -m unittest discover -s tests -v
python3 -B -m dashboard
```

测试以 `OK` 结束。最后一条命令会保持运行。打开 [本地看板](http://127.0.0.1:8787/) 或 [动效回放](http://127.0.0.1:8787/flow)。端口被占用时加 `--port 0`，使用终端打印的地址。按 `Ctrl+C` 停止。可切换中英文，英文入口为 [English UI](http://127.0.0.1:8787/?lang=en)。

![桌面版五分钟 K 线、盘口与虚构账本](docs/images/dashboard.png)

看板默认停在最后一帧。拖动进度条核对每笔成交前后的现金与持仓，点「回放」从头播放。动效页可切换棱镜、方阵和流星雨，播完自动停住。开启系统的减弱动态效果后直接显示末帧。

手机截图展示窄屏布局。服务只监听本机回环地址。

## 用自己的数据训练和验证

先停止刚才的看板。首次尝试请使用没有 `local/` 的新解压目录。旧实验再次运行会替换 `local/replay.json`，需要保留时请先另存结果。

```sh
python3 -B -m dashboard.lab init
```

它会在 `local/` 生成空的 `strategy.py` 和虚构的 `trades.csv`，保留已有文件。**仅在确认脚本是刚生成的空模板或自己信任的代码后执行下一步**。脚本拥有普通本机 Python 进程的权限。

```sh
python3 -B -m dashboard.lab run
python3 -B -m dashboard --local-replay
```

打开终端打印的地址，确认显示「本地验证账本」。默认示例将 600 条记录按时间分为前 480 条训练、后 120 条验证。空模板运行后净值为 1,000 USDC，盈亏为零。自行在 `fit(history)` 里训练模型，在 `decide(model, tick, account, orders)` 里返回模拟订单。修改后停止旧服务，重新执行上面两条命令。

[训练手册](docs/lab.md) 包含 CSV 格式、接口、参数和检查清单。用户脚本、训练数据和结果都留在 `local/`，默认由 Git 忽略。启动本地验证看板后，同机其他进程也可以读取展示数据，详见[安全说明](SECURITY.md)。

## 可选的公开行情

```sh
python3 -B -m dashboard --market hyperliquid --port 0
```

打开看板后，Python 向 Hyperliquid 读取 HYPE/USDC 的公开盘口和已收盘的五分钟 K 线。无需 API 密钥或钱包地址。行情不可用时会明确提示。此开关只改变行情区，账本仍按所选回放文件显示。详见[接入步骤与排错](docs/hyperliquid.md)。

## 源码入口

| 要改的部分 | 从这里开始 |
| --- | --- |
| 页面、只读路由和启动参数 | [本机服务](dashboard/__main__.py) |
| 交易对识别、盘口、K 线 | [行情适配](dashboard/market.py) |
| 限价订单、部分成交、撤单、冻结、手续费和成本 | [模拟撮合](dashboard/engine.py) |
| 演示输入、个人训练接口和结果校验 | [演示](dashboard/demo.py) · [训练](dashboard/lab.py) · [载入](dashboard/replay.py) |
| 双语网页与动效绘制 | [看板](dashboard/static/app.js) · [Canvas 动效](dashboard/static/flow.js) · [样式](dashboard/static/flow.css) |

仅限研究和模拟。没有真实下单、签名或资产操作接口。模拟采用简化撮合，实际成交、排队和费用可能不同。

## 许可证

本仓库公开的代码和文档采用 [MIT 许可证](LICENSE)。
