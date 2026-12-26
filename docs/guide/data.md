# 获取数据

回测需要未复权行情、独立交易日历、证券类别和历史规则。可以让 DoriData 下载股票、ETF 日线，也可以导入 NumPy 矩阵、CSV 或 DataFrame。各入口都生成 `MarketData`，策略和账户使用相同的字段和单位。

## 通过 DoriData 获取免费日线

安装 `doribt[doridata]` 后，`MarketData.from_doridata` 可以按证券和日期取数。默认依次尝试 BaoStock、新浪、腾讯、东方财富。新浪、腾讯和东方财富可直接访问，使用 BaoStock 另需安装 `doridata[baostock]`。同一只证券的整个区间采用一个来源，最终选择可在 `data.source` 和回测运行记录中查看。

下面是[快速回测示例](quickstart.md)中获取中芯国际日线的完整函数。行情来自腾讯，交易日与上市首五日的交易条件由调用方提供。

```{literalinclude} ../../examples/doridata_daily.py
:language: python
:start-at: from datetime import date
:end-before: def daily_reversal
```

### 更换证券或日期

| 输入 | 如何准备 |
| --- | --- |
| `calendar` | 使用独立的交易所日历，列出区间内的交易日。这样即使供应商整天漏数也能发现。 |
| `instruments` 和 `rules` | 声明证券代码、类别与市场规则。例如样本的 `688981.SH` 是科创板股票，分类为 `sse_star`。 |
| `facts` | 每只证券、每个交易日填写一条 `SessionFacts`。提供当日上下限价，来源缺少交易状态时一并补充。只有当日确实无价格限制时才同时留空限价并设 `unrestricted=True`。 |
| `actions` 和 `adjustments` | 样本涉及分红送转时传入公司行动。策略若需按当时可知信息读取复权窗口，另传调整因子。 |
| `policy` 和 `facts_source` | `Policy(sources=("sina",), references=("tencent",))` 表示用新浪取数、腾讯独立核价。`facts_source` 可保存交易事实的公告或数据出处。 |

缺日、来源失败或核价冲突时，连接器报告证券和具体原因。独立使用 DoriData 还能读取 QMT 分钟线、BaoStock 分红送转、Tushare 估值与财报，以及 Nasdaq 美国指数和 ETF 历史行情。DoriBT 的这个入口用于未复权日线，已有分钟行情通过 `MarketData.from_minutes` 接入。[DoriData 来源、字段与取数条件](https://github.com/DorisLab/DoriData/blob/main/docs/sources.md) · [分钟行情](minutes.md)

## 从 NumPy 矩阵直接导入日线

如果已有开、高、低、收和成交量的二维数组，用 `MarketData.from_arrays` 可以省去逐行构造字典的开销。矩阵须为不带掩码的 `np.ndarray`，形状都是 `(交易日数, 证券数)`，行跟随严格递增的 `calendar`，列跟随 `instruments`。导入前请按这两个轴对齐数据。NumPy 数组没有证券标签，同形状的列顺序错位无法靠数值检查发现。

{download}`下载三日双证券示例 <../../examples/daily_arrays.py>`，运行 `python daily_arrays.py`。安装 `doribt[numba]` 后可加 `--backend numba`，无需 C 扩展。示例第二天 B 停牌，第三天两只证券各持有 100 份。

```{literalinclude} ../../examples/daily_arrays.py
:language: python
:start-at: def sample()
:end-before: def main()
```

| 参数 | 输入约定 |
| --- | --- |
| `open`、`high`、`low`、`close` | 价格单位为元，最多四位小数，须符合当日最小价位。建议使用 `float64`。多余小数会被拒绝，请按数据来源的报价精度准备。 |
| `volume` | 非负整数股或份，最多 10¹²。停牌、未上市及摘牌时为零。 |
| `status` | 统一状态可传 `TradingStatus.TRADING` 或 `"trading"`，不接受单个整数 `0`。逐格指定时传整数矩阵，0 正常、1 停牌、2 未上市、3 已摘牌。正常和停牌均须给出正的 OHLC 估值，未上市或摘牌的四个价位均填 `np.nan`。 |
| `upper_limit`、`lower_limit` | 两项都必填。全表无限制时均传 `None`。部分格子无限制时两矩阵的对应位置均填 `np.nan`。不能用零代替缺值。 |
| `rules`、`actions`、`adjustments` | 与逐行日线传入相同的历史规则、公司行动和调整因子。不会自动推断交易资格。 |

导入时独立保存整数快照，修改输入数组不会改变回测。相同的行情、来源、日历、证券、规则、公司行动和调整因子会得到与逐行入口一致的 `data.fingerprint`。`data.bars` 是只读序列，矩阵导入时按需生成单行，读取整列价格用 `data.prices("close")`。多次试参应复用 `Backtest`，详见[批量回放](../scheduled-execution.md)。分钟数据继续使用 `MarketData.from_minutes`。

## 日线 CSV

CSV 使用 UTF-8，包含以下列；成交量以股／份计，价格为人民币元、未复权。

```text
session,symbol,status,open,high,low,close,volume,upper_limit,lower_limit
2025-01-02,DEMO,trading,10,10,10,10,500000,12,8
2025-01-03,DEMO,trading,10,10,10,10,500000,12,8
2025-01-06,DEMO,trading,11,11,11,11,500000,12,8
```

保存为 `bars.csv`，运行同一示例的 CSV 入口：

```{literalinclude} ../../examples/csv_backtest.py
:language: python
```

{download}`下载脚本 <../../examples/csv_backtest.py>`。这组三日人工数据的期末权益为 10,895 元。接入自己的数据时，替换脚本中的交易所日历与证券配置；独立日历用于发现整日缺失的行情。

## 从 DataFrame 或数据服务转换

将表格转换为字典行后调用 `MarketData.from_records(...)`，例如 pandas 的 `frame.to_dict("records")`。已有 pandas 表格可以直接转换；接入前统一原始价格、股／份单位、时区和空值格式。

每个交易日、每个声明证券必须恰有一行。停牌用 `status="suspended"`、零量和明确估值；上市前／退市后用对应状态及空价格。没有价格限制时，保留 `upper_limit` 和 `lower_limit` 两列并同时留空。

`china_rules` 按证券分类生成历史制度，行情行提供每日涨跌停价与交易状态。特殊证券的分类和规则见[市场规则](../china-market.md)。

## 复权与公司行动

成交和记账始终使用原始价。分红送转通过 `CorporateAction` 输入；策略需要连续研究价格时，通过 `PriceAdjustment` 提供当时可知的单次事件因子，再调用 `ctx.history(..., adjustment="asof")`。

这样，研究窗口获得连续价格，账户按原始价和分红事实记账。完整字段见[行情与数据](../data-contract.md)和[分红送转](../corporate-actions.md)。

## 覆盖检查与北交所日线

{download}`下载跨换码日离线样例 <../../examples/bse_history.py>`。芭薇股份从 837023.BJ 切换为 920123.BJ，人工行情让 101 股跨日持仓的现金、可卖量和卖出款可以逐项核算。

对 CSV 的 `csv.DictReader` 或字典行调用 `inspect_daily_records(rows, calendar=days, symbols=symbols, rules=rules)`，返回 `CoverageIssue` 元组，记录逐行解析或校验问题以及缺失的证券和日期。检查会消费迭代器，后续导入请重新打开文件或使用已物化的行。它不会补出缺行，也不能替代完整的 `MarketData` 校验。独立取得停牌或上市事实后，可传 `known_status={(symbol, day): "suspended"}` 解释缺行。缺乏事实的日期标为 unknown。检查在导入阶段运行，回测和参数扫描复用已经构造的 MarketData。

北交所选 `bse_stock` 并显式选用有访问条件的来源。安装 `doribt[doridata]` 时要求 `0.5.13 <= DoriData < 0.6`。默认 `bj_code_mode="trading"` 按证券和日期查询。若单独安装了不支持试点换码的旧版 DoriData，连接器会在请求北交所行情前提示升级。六只[试点股](https://www.bse.cn/important_news/200025487.html)从 [2025-05-06](https://www.bse.cn/important_news/200025603.html) 切换，例如艾融软件在此前用 `830799.BJ`，当天起用 `920799.BJ`。其余该批存量股从 [2025-10-09](https://www.bse.cn/important_news/200026735.html) 切换。只对使用新代码保存全段历史的来源传入 `bj_code_mode="canonical"`。

持仓始终使用传入的证券标识；同一只证券的新旧代码不得同时作为两个标的。独立确认的上市前或退市后日期可填 `SessionFacts.status` 与 `source`，有独立估值的停牌日期可填 `valuation` 与 `source`。其他缺失行情仍会阻止导入。[DoriData 来源说明](https://github.com/DorisLab/DoriData/blob/main/docs/sources.md)
