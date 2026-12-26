# 市场规则

`china_rules(profiles, start=..., end=..., overrides=...)` 为明确分类的证券建立历史
`RuleBook`。沪深预设从 **2015-09-09** 开始，最近一次全面核验日为 **2026-10-12**。之后的日期沿用最后生效规则。科创板从
**2019-07-22** 起提供规则。北交所普通股预设的核验日为 **2026-12-08**。各类别的核验日可查 `rules.provenance()["reviewed_on_by_profile"]`。请求区间与证券分类在构造规则时校验。

```python
from doribt import china_rules

rules = china_rules(
    {"600519.SH": "sse_main", "159915.SZ": "szse_equity_etf"},
    start="2016-01-01",
    end="2026-12-08",
)
```

把 `rules` 传给 `MarketData.from_doridata`、`from_arrays`、`from_records`、`from_csv` 或 `from_minutes`。
证券代码用于标识标的，分类由调用方按回测期间的真实身份和资格指定。`Instrument.kind`
与预设不一致会失败。混合包含科创板的长历史时，科创板规则从开市日期开始，之前的行情
必须是 `unlisted`；提前声明为交易中会因缺少历史规则失败。

## 支持矩阵

本页数量上限对应交易所限价申报范围。执行仍采用独立的下一 bar 开盘与滑点模型，
不模拟限价队列、盘中触价和市价申报保护。

| 分类 | 买入最小量/增量 | 卖出最小量/增量 | 单笔上限 | tick | 买入后可卖 |
| --- | --- | --- | --- | --- | --- |
| `sse_main`、`szse_main` 普通主板 A 股 | 100/100 | 100/100 | 100 万股 | 0.01 元 | 下一交易日 |
| `sse_star` 科创板普通流通股 | 200/1 | 200/1 | 10 万股 | 0.01 元 | 下一交易日 |
| `szse_chinext` 创业板普通流通股 | 100/100 | 100/100 | 2020-08-24 前 100 万，此日起 30 万股 | 0.01 元 | 下一交易日 |
| `sse_equity_etf`、`szse_equity_etf` 境内股票 ETF | 100/100 | 100/100 | 100 万份 | 0.001 元 | 下一交易日 |
| `sse_bond_etf`、`sse_gold_etf` | 100/100 | 100/100 | 100 万份 | 0.001 元 | 当日成交后 |
| `szse_bond_etf`、`szse_gold_etf` | 100/100 | 1/1 | 100 万份 | 0.001 元 | 当日成交后 |
| `sse_cross_border_t0_etf`、`szse_cross_border_t0_etf` | 100/100 | 100/100 | 100 万份 | 0.001 元 | 当日成交后 |

跨境 T+0 分类用于**当期具有当日回转资格**的 ETF，按基金历史元数据和适用名单选择。
北交所普通现金股票使用 `bse_stock`，从 2021-11-15 开市起支持。买卖最少 100 股，此后 1 股递增，单笔上限 100 万股，报价单位 0.01 元，买入后下一交易日可卖。每日实际涨跌停价或确认无限制的事实由行情提供。

以分钟策略的卖出信号为例，当天新买的境内股票 ETF 份额下一交易日才可卖，昨天买入的底仓今天仍可卖。
换成黄金 ETF 的分类后，当天新买的份额也可以在成交后卖出。同一段策略代码可以直接读取账户的可卖数量。[分钟做 T 示例](tutorials/intraday-t.md)

不足正常最小卖出量的剩余持仓允许一次完整清仓；零股清仓按此账户规则执行。
固定股数 `ctx.order` 越过单笔上限会被拒绝。日线持续目标每只证券每天至多提交一张子单。分钟线可以在上一张子单全成后，下一根 bar 继续提交；同一目标同一时点至多有一张活动子单。部分成交的余单沿用原申报，日终到期后按次日规则重新拆单。

数量上限、步长、最小价位按首次可执行的 bar 检查。2020-08-21 收盘发出的创业板 40 万股买单在 08-24 已超单笔上限。同样数量的持续目标，在资金、流动性和其他条件满足时可拆成 30 万股与 10 万股。科创板 100001 股目标可拆成 99801 股和 200 股，避免留下无法新申报的 1 股。

`settlement_days` 是买入后等待的**交易日数**：0 为当日可卖，1 为下一交易日。
这个字段控制持仓批次的可卖日。
分钟策略仍须等待成交确认，最早下一根 bar 提交/执行后续交易。

## 历史费用与日期

| 成交日期区间 | 股票卖出印花税 | 股票双向过户费 |
| --- | --- | --- |
| 2015-09-09 至 2022-04-28 | 0.001 | 0.00002 |
| 2022-04-29 至 2023-08-27 | 0.001 | 0.00001 |
| 2023-08-28 起 | 0.0005 | 0.00001 |

此表为沪深股票费用。北交所开市至 2022-04-28 的双向过户费率为 0.000025，自 2022-04-29 起为 0.00001。表内 ETF 买卖不另计这两项。数值均为小数比例，并按成交日生效。
2015-08-01 已完成沪深过户费计费基数统一；更早沪市面值计费、最低收费及旧股息税
尚需独立模型。预设从 2015-09-09 起采用统一的历史规则与税务口径。

`Costs.commission` 是券商佣金假设，可包含经手费/证管费，但应排除引擎已另计的
印花税与过户费。按你的券商费率填写。2023 年经手费下调不能在已含规费的佣金之外
再自动收费；不同历史报价、最低佣金减免和费用打包方式由用户明确输入。

股息税属于独立账户政策，见[权益模型](corporate-actions.md)。交易规则覆盖不会改变
税务身份与股息税政策版本。

## 按证券和日期覆盖规则

`RuleOverride` 必须恰好指定 `symbol` 或 `profile`，并提供闭区间日期、非空
`changes`、原因 `reason`、来源 `source` 与自定义 `version`。
`changes` 的键必须是 `TradingRule` 字段；声明保存只读副本。

```python
from doribt import RuleOverride, china_rules

rules = china_rules(
    {"DEMO": "sse_equity_etf"},
    start="2025-01-02",
    end="2025-01-03",
    overrides=[
        RuleOverride(
            symbol="DEMO",
            start="2025-01-03",
            end="2025-01-03",
            changes={"settlement_days": 0},
            reason="测试同日买卖的 T+0 情景",
            source="用户研究假设",
            version="t0-scenario-1",
        ),
    ],
)
```

这只改变 DEMO 在 2025-01-03 成交买入的可卖延迟。2025-01-02 仍按 T+1；
覆盖日期之外及其他字段继续沿用预设。对于股票，覆盖可卖延迟也不会移除成交日印花税。

已有规则簿也可使用 `rules.with_overrides([...])`，返回独立对象。
profile 覆盖例如 `RuleOverride(profile="sse_main", ...)`，会应用于规则簿内已声明
此 profile 的证券；自定义规则簿没有分类时不能猜测匹配。优先级为：

1. 内置或调用者明确构造的基础规则。
2. 用户 profile 覆盖。
3. 用户证券覆盖。

同级同证券同字段的有效期重叠会失败，即便值相同；不同字段允许重叠。
证券层优先于 profile 层，不依赖列表或分次调用顺序。仅替换声明字段，
覆盖后每一层的完整规则须通过数量、tick、比例与类型校验。
未知证券/profile、覆盖日期越出基础规则或跨越缺口均失败，不能以 override 扩大
未经核验的官方范围。高级调用者仍可明确构造自己的历史 `RuleBook`。

显式构造自定义 `RuleBook` 时，`RulePeriod.end` 可使用 `date.max`
（`9999-12-31`）作为闭区间终点，`RuleOverride` 也可以覆盖该终点。
覆盖须完全落在基础规则连续覆盖的日期内；`china_rules` 的日期范围仍按页首所列区间校验。

覆盖会在官方断点及覆盖起止日切分 `RulePeriod`，保留其余官方变化。
例如只覆盖 `settlement_days`，不会掩盖 2023-08-28 印花税减半。
买入批次在成交时固定可卖交易日；之后的规则不会追溯解锁旧批次或重新锁定已可卖股份。

行情指纹与 `run_info.data.rule_provenance` 保存规则包版本、分类及全部覆盖声明，
最终生效规则仍在 `run_info.data.rules`。改变原因或覆盖，即便数值相同，也产生不同
来源指纹。规则簿和 RunInfo 为独立快照，新增覆盖不会改变旧运行。

完整的 1/5 分钟做 T、原生 T+0 与 T+1 底仓比较见[分钟教程](guide/minutes.md#分钟做-t-与日期化覆盖)。

## 每日事实与执行边界

预设提供数量、报价、可卖延迟与上述法定费用。**真实每日 upper_limit/lower_limit
仍由行情输入提供**，包括除权参考价、风险警示、IPO 无涨跌幅限制日及退市整理过渡。
确认无价格涨跌幅限制时明确填空；不能把“无价格涨跌幅限制”当成不存在临停或其他约束。

2020-08-24 部分创业板 ETF 的涨跌幅改为 20%，当期名单包括 159915。
2023-04-10 主板注册制 IPO 前五个交易日无涨跌幅限制。
2026-07-06 沪深主板风险警示股涨跌幅调整为 10%，盘后固定价格交易扩围，上交所基金
收盘阶段改为集合竞价。2026 规则来源已进入新规则段；这些特殊状态和交易阶段不会由
普通 profile 或可卖延迟自动生成。通过 `china_rules(..., risk_warnings=[RiskWarningPeriod(symbol, start, end, source)])` 传入有公告依据的风险警示区间。沪深主板从 2026-07-06 起支持单一普通现金账户单只 50 万股日买入上限，北交所从 2026-08-31 起为 20 万股。核对当日已买、未撤余量及新申报，撤单释放额度，卖出不返还额度。固定股数单超限拒绝，目标子单依当日剩余额度分日执行。该场景使用 `RunConfig` 或 `BarExecution`。每只证券独立核算，组合列顺序不影响额度。可下载{download}`多证券限额示例 <../examples/order_limits.py>`，对照固定委托和持续目标。盘中盘口价格笼子、跨账户交易和大宗交易均在此模型范围之外。

分钟仅接收当前 09:30–11:30、13:00–15:00 网格；输入 `phase="auction"` 的 bar
估值但不模拟成交。提供方须正确标记集合竞价、盘中停牌及 2016 年短暂指数熔断期间
不可交易的 bar，不能用普通可成交数据补齐停牌。盘后时段、市价/价格笼子、竞价排队
和临停触发重建不在当前成交模型中。行情真实边界不会被规则覆盖静默改写。

## 依据与核验

- 上交所[2020 历史规则及修订](https://www.sse.com.cn/lawandrules/sselawsrules2025/repeal/rules/c/c_20200313_10785127.shtml)、深交所[2006 基础交易规则](https://www.szse.cn/disclosure/notice/general/t20060515_499577.html)及[2020 规则](https://www.szse.cn/disclosure/notice/general/t20201231_584050.html)：数量、报价与交收；已被替代的版本仍作为当期历史依据。
- 上交所[2015 费用统一说明](https://www.sse.com.cn/aboutus/mediacenter/hotandd/c/c_20150912_3988866.shtml)、港交所[中国结算 2022 过户费修订对照](https://www.hkex.com.hk/-/media/HKEX-Market/Services/Rules-and-Forms-and-Fees/Rules/SEHK/Securities/Rule-Update_Rules-of-the-Exchange/049_22_SEHK_Reduction-of-transfer-fee_e_markup.pdf)：注意 2022-04-29 成交生效日与后来规则文字更新日期的区别。
- 财政部[2008 单边印花税](https://www.mof.gov.cn/zhengwuxinxi/caizhengxinwen/200809/t20080919_76432.htm)、税务机关[2023 减半公告](https://shanghai.chinatax.gov.cn/zcfw/zcfgk/yhs/202308/t468451.html)及深交所[经手费调整](https://www.szse.cn/disclosure/notice/t20230818_602805.html)。
- 上交所[科创板问答](https://edu.sse.com.cn/tib/qa/c/4761956.shtml)、深交所[创业板 2020 规则](https://docs.static.szse.cn/www/disclosure/notice/general/W020200612831351578076.pdf)与[涨跌幅调整基金名单](https://docs.static.szse.cn/www/aboutus/trends/conference/W020200821767425488573.pdf)。
- 上交所[债券/黄金 ETF 当日回转说明](https://edu.sse.com.cn/best/article/mcontent/c/4731123.shtml)及[债券 ETF 业务指南](https://www.sse.com.cn/lawandrules/guide/jjznlc/c/c_20200722_3986154.shtml)；深交所[债券 ETF](https://investor.szse.cn/knowledge/fund/etf/t20170503_538835.html)与[黄金 ETF](https://investor.szse.cn/knowledge/fund/etf/t20170503_538836.html)数量和报价说明。
- 沪市[跨境当日回转通知](https://www.sse.com.cn/lawandrules/sselawsrules/repeal/rules/c/c_20230418_5720107.shtml)、深市[2015-01-19 生效通知及名单](https://www.szse.cn/disclosure/notice/general/t20150109_501348.html)。产品资格仍须按历史事实确认。
- 上交所[2026 修订说明](https://www.sse.com.cn/aboutus/mediacenter/hotandd/c/c_20260424_10816474.shtml)及[正式规则与暂缓条文](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)、深交所[2026 规则](https://docs.static.szse.cn/www/lawrules/rule/trade/W020260424690713155663.pdf)。

[历史权益示例](https://github.com/DorisLab/DoriBT/blob/main/examples/historical_rules.py)继续使用
超捷股份公开分配事实与人工行情，独立预期为 500 元分红、800 股转增、交易费用 29.32 元、
股息税 100 元、期末现金 19870.68 元。运行该例可逐项核对分红、送转、费用与税款。

北交所依据见[交易规则](https://www.bse.cn/jygl_list/200028217.html)、[条款生效通知](https://www.bse.cn/jygl_list/200029608.html)和[过户费调整](https://jrj.sh.gov.cn/SCDT197/20220429/f715759a877b4158812eb6df70ccb49e.html)。
