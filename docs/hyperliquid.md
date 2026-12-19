# 读取 Hyperliquid 的 HYPE / USDC 现货行情

## 启动与核验

在项目根目录运行 `python3 -B -m dashboard --market hyperliquid --port 0`。终端显示 `market=hyperliquid`，打开打印出的本机地址。页面右上角会显示「公开行情」及盘口时间，动效页的盘口标为 Hyperliquid。时间采用 UTC。

在同一地址后加 `api/market`，检查返回的 `source` 为 `hyperliquid`、`bids` 与 `asks` 非空、`candles` 有 72 行。价格和数量均为十进制字符串。每根 K 线为 `[开盘毫秒时间, 开, 高, 低, 收, 成交量]`。图上的大号价格取最后一根已收盘 K 线的收盘价，右侧为盘口快照，二者可能不同。

浏览器只访问本机。Python 在页面请求时通过 HTTPS 向 `https://api.hyperliquid.xyz/info` 发送三个 JSON POST 请求。读行情无需交易凭据。没有签名和真实委托功能。实现见 [market.py](../dashboard/market.py)。

## 请求顺序

1. 发送 `{"type":"spotMeta"}`。按 `tokens[].index` 找币种名称，在 `universe` 里找两个代币顺序恰好为 HYPE、USDC 的交易对，以交易对的 `index` 组合出 `@编号`。不能直接用代币编号或永续合约标识。见[官方现货元数据](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/spot)。
2. 按 UTC 毫秒取最近的五分钟边界 `end`。下面用变量表示计算过程，`coin` 是上一步获得的现货标识。

```python
{"type": "candleSnapshot", "req": {
    "coin": coin, "interval": "5m",
    "startTime": end - 72 * 300_000, "endTime": end - 1,
}}
```

3. 发送 `{"type": "l2Book", "coin": coin}`。`levels[0]` 为买盘，`levels[1]` 为卖盘，读取每档的 `px` 和 `sz`，各保留最多 20 档。接口细节见[官方 Info 文档](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint)。

## 出错时

- 可见页面约每 15 秒读取一次。服务端合并 10 秒内的重复请求，失败也会短暂缓存。这是快照，无法用于逐笔重建历史撮合顺序。
- 请求超时、交易对异常、盘口交叉或过时、缺失已收盘 K 线时，本机 `/api/market` 返回 HTTP 503。检查系统时钟、网络连通性、HTTPS 证书和上游可用性。等下一次刷新，不要关闭证书校验。
- 恢复离线演示时，停止该服务并运行 `python3 -B -m dashboard`。页面会显示「虚构行情」。
- 行情和账本各自独立。公开行情不会自动导入训练集。用于训练的逐笔数据格式见[训练手册](lab.md)。
