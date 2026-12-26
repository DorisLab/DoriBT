"""Verify an actual distribution, outside the checkout and its editable venv."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]

SMOKE = """
import importlib.util
import hashlib
import json
import sys
from importlib.metadata import distribution
from pathlib import Path
import numpy as np
import doribt
from dataclasses import replace
from doribt import (
    CorporateAction, Instrument, MarketData, RuleBook, RulePeriod, TradingRule, WeightTargets,
    PriceAdjustment, china_rules, Backtest, BarExecution, FixedTicks, PositionTargets, RuleOverride
)
assert importlib.util.find_spec('doribt.experimental') is None

backend = sys.argv[1]
assert sys.flags.utf8_mode == 1, 'Isolated installation checks require explicit UTF-8 mode'
assert 'numba' not in sys.modules, 'Importing DoriBT must not import Numba'
assert 'matplotlib' not in sys.modules, 'Importing DoriBT must not import plotting dependencies'
assert 'doridata' not in sys.modules, 'Importing DoriBT must not import its market data connector'
assert not set(('pandas','polars','optuna','scipy','sklearn','sqlite3')).intersection(sys.modules)
installed = distribution('doribt')
assert doribt.__version__ == installed.version, 'Package and distribution versions must agree'
assert Path(doribt.__file__).samefile(installed.locate_file('doribt/__init__.py'))
origin = json.loads(installed.read_text('direct_url.json'))
assert 'archive_info' in origin, 'Must load a wheel, not an editable source tree'
for name, expected_hash in json.loads(sys.argv[2]).items():
    assert hashlib.sha256(installed.locate_file(name).read_bytes()).hexdigest() == expected_hash
if backend == 'python':
    assert importlib.util.find_spec('numba') is None, 'Base install unexpectedly includes Numba'
sessions = ['2025-01-02', '2025-01-03', '2025-01-06']
rule = TradingRule(price_tick='.01', buy_minimum=100, buy_step=100, sell_step=100,
                   settlement_days=1, stamp_duty_sell=0, transfer_fee=0)
data = MarketData.from_records(
    [dict(session=session, symbol='A', status='trading', open=price, high=price,
          low=price, close=price, volume=1000, upper_limit=None, lower_limit=None)
     for session, price in zip(sessions, (10, 10, 11), strict=True)],
    calendar=sessions, instruments=[Instrument(symbol='A', kind='stock')],
    rules=RuleBook((RulePeriod(symbol='A', start='2025-01-02', end='2025-01-06',
                              rule=rule, source='test', version='1'),)), source='test',
    actions=[CorporateAction(action_id='dividend', symbol='A', kind='distribution',
                             announced='2025-01-02', record_date='2025-01-03',
                             ex_date='2025-01-06', pay_date='2025-01-07',
                             cash_per_share=1, source='synthetic wheel check')],
    adjustments=[PriceAdjustment(action_id='dividend', factor='.9', known_on='2025-01-03',
                                 source='synthetic reference ratio')])
assert data.prices('close').tolist() == [[10.0], [10.0], [11.0]]
assert len(data.fingerprint) == 64
adjusted = data.prices('close', adjustment='asof', as_of='2025-01-06')[:,0]
np.testing.assert_allclose(adjusted, [9,9,11])
targets = WeightTargets(sessions=data.sessions, weights={'A': [.95, 0, 0]})
formal = doribt.Backtest(data, initial_cash=10000).run(targets, backend=backend)
np.testing.assert_array_equal(formal.equity, [10000.,9995.,11610.])
assert [fill.quantity for fill in formal.fills] == [900, -900]
assert formal.dividend_receivable[-1] == 900
assert formal.tax_payable[-1] == 180
assert formal.taxes[0].amount_units == 1_800_000
assert formal.tax_payments == ()
historical = china_rules({'A': 'sse_star'}, start='2025-01-02', end='2025-01-06')
assert historical.periods[0].rule.sell_minimum == 200
assert historical.periods[0].rule.order_maximum == 100000
assert formal.run_info.to_dict()['data']['fingerprint'] == data.fingerprint
from doribt import MinuteClock
clock = MinuteClock.build(data.sessions[:1], '5min')
minutes = MarketData.from_minutes(
    [dict(timestamp=point, phase='continuous', symbol='A', status='trading',
          open=10, high=11, low=9, close=10, volume=1000, upper_limit=12, lower_limit=8)
     for point in clock.timestamps],
    calendar=data.sessions[:1], frequency='5min', instruments=data.instruments,
    rules=data.rules, source='wheel minute fixture')
minute_result = Backtest(minutes, execution=BarExecution(slippage=FixedTicks(1))).run(
    lambda ctx: ctx.order('A', 200, valid_for='day') if ctx.bar_index == 0 else None,
    backend=backend)
assert len(minute_result.orders) == 1 and len(minute_result.fills) == 4
assert minute_result.orders[0].filled == 200
assert minute_result.orders[0].commission == 5
assert minute_result.fills[0].timestamp == clock.timestamps[1]
minute_targets = PositionTargets(sessions=minutes.timeline, quantities={'A': [200]*48})
scheduled = Backtest(minutes, execution=BarExecution(slippage=FixedTicks(1))).run(
    minute_targets, backend=backend)
np.testing.assert_array_equal(scheduled.cash_units, minute_result.cash_units)
assert scheduled.run_info.to_dict()['execution_path'] == 'scheduled_segments'
assert len(scheduled.fills) == 4
batch = Backtest(minutes, config=doribt.RunConfig(backend=backend))
mix = batch.run_many({
    'shares': minute_targets,
    'monthly': WeightTargets(sessions=minutes.timeline, weights={'A': [.1]*48},
                             rebalance_on=[minutes.timeline[10]])
}, workers=2 if backend == 'numba' else 1)
assert list(mix) == ['shares', 'monthly']
assert len(mix['monthly'].intents) == 2
assert mix['shares'].fills == batch.run(minute_targets).fills
inputs = doribt.StrategyInputs(batch)
active = inputs.select(lambda x: x.volume > 0)
weighted = active.allocate(lambda mask: mask * .1).weights()
info = batch.run(weighted).run_info.to_dict()['strategy']
assert info['composition']['market_sha256'] == minutes.fingerprint
assert info['composition']['steps'][-1]['stage'] == 'allocate'
seen = []
decision = batch.run(lambda ctx: seen.append(ctx.history_matrix(bars=2).shape),
                     decision_on=[minutes.timeline[4]])
assert seen == [(2, 1)] and len(decision.sessions) == len(minutes.timeline)
for policy, expected in [('strict', []), ('cap', [10]), ('cost', [10.02])]:
    boundary_config = doribt.RunConfig.from_dict({
        'slippage_value': 2, 'slippage_policy': policy, 'participation': .1, 'backend': backend})
    boundary = Backtest(data, config=boundary_config).run(
        lambda ctx: ctx.order('A', 100) if ctx.bar_index == 0 else None)
    assert [fill.price for fill in boundary.fills] == expected
    assert boundary.run_info.to_dict()['execution']['slippage_policy'] == policy
    if boundary.fills:
        assert boundary.fills[0].reference_price == 10
        assert boundary.fills[0].slippage_cost == (2 if policy == 'cost' else 0)
config = doribt.RunConfig.from_dict({'commission': 0, 'minimum_commission': 1, 'backend': backend})
gap = replace(data, actions=(), adjustments=(), bars=tuple(
    replace(bar, open=102000, high=102000, low=102000, close=102000) if i else bar
    for i, bar in enumerate(data.bars)))
gap_config = doribt.RunConfig(initial_cash=10000, costs=doribt.Costs(
    commission=0, minimum_commission=0), execution=BarExecution(participation=1), backend=backend)
funded = Backtest(gap, config=gap_config).run(
    lambda ctx: ctx.target_positions({'A': 500}) if ctx.bar_index == 0 else None)
assert funded.holdings[-1, 0] == 500 and funded.cash[-1] == 4900
compiled_daily = Backtest(gap, config=gap_config).run(PositionTargets(
    sessions=gap.timeline, quantities={'A': [500]*3}))
for name in ('equity_units', 'cash_units', 'holdings', 'sellable'):
    np.testing.assert_array_equal(getattr(compiled_daily, name), getattr(funded, name))
assert compiled_daily.orders == funded.orders
assert compiled_daily.intents == funded.intents
assert compiled_daily.fills == funded.fills
assert compiled_daily.tax_lots == funded.tax_lots

capped = Backtest(gap, config=gap_config).run(
    lambda ctx: ctx.order('A', 500, max_spend=5000) if ctx.bar_index == 0 else None)
assert capped.orders[0].filled == 490 and capped.orders[0].reason == 'spending_limit'
weighted = Backtest(gap, config=gap_config).run(WeightTargets(
    sessions=gap.timeline, weights={'A': [.5]*3}, sizing='execution'))
assert weighted.holdings[-1, 0] == 400 and weighted.intents[0].sizing == 'execution'
assert weighted.intents[0].sized_at == gap.timeline[1]
schema = doribt.ParameterSet({
    'quantity': doribt.Parameter(type='int', default=100, minimum=100, step=100)})
def research_strategy(ctx, *, quantity):
    ctx.record(equity=ctx.account.equity)
    if ctx.bar_index == 0:
        ctx.order('A', quantity, valid_for='day')
research = Backtest(minutes, config=config).run(research_strategy, parameter_schema=schema)
assert research.orders[0].commission == 1
assert len(research.outputs['strategy'].series['equity'].values) == 48
research = research.analyze('custom', lambda r: doribt.ResearchOutput(
    metrics={'score': doribt.Metric(1)}))
assert research.report().stats['return_periods'] == 1
research.export(Path.cwd() / 'daily-research', daily=True)
daily_report = json.loads((Path.cwd() / 'daily-research' / 'report.json').read_text())
assert daily_report['stats']['total_pnl'] == -1
output = formal.export(Path.cwd() / 'report', periods_per_year=252, plot=backend == 'numba')
manifest = json.loads((output / 'manifest.json').read_text(encoding='utf-8'))
assert manifest['schema'] == 'doribt.export/1'
assert json.loads((output / 'stats.json').read_text())['fill_count'] == 2
for name, facts in manifest['files'].items():
    assert hashlib.sha256((output / name).read_bytes()).hexdigest() == facts['sha256']
if backend == 'numba':
    assert (output / 'equity.png').stat().st_size > 1000
if backend == 'python':
    assert importlib.util.find_spec('matplotlib') is None
    assert importlib.util.find_spec('doridata') is None
    try:
        MarketData.from_doridata([], calendar=sessions, instruments=data.instruments,
                                 rules=data.rules)
    except ImportError as error:
        assert 'doribt[doridata]' in str(error)
    else:
        raise AssertionError('Missing DoriData dependency must be explicit')
    try:
        formal.plot()
    except ImportError as error:
        assert 'doribt[plot]' in str(error)
    else:
        raise AssertionError('Missing plotting dependency must be explicit')
    try:
        doribt.Backtest(data).run(targets, backend='numba')
    except ImportError as error:
        assert 'doribt[numba]' in str(error)
    else:
        raise AssertionError('Formal engine must not silently fall back either')
exec(compile(sys.argv[3], 'quickstart.py', 'exec'), {})
daily_scope = {'__name__': 'installed_daily'}
exec(compile(sys.argv[5], 'daily_arrays.py', 'exec'), daily_scope)
limits_scope = {'__name__': 'installed_limits'}
limits_source = Path(sys.argv[6]).read_text(encoding="utf-8")
exec(compile(limits_source, 'order_limits.py', 'exec'), limits_scope)
limits_scope['demo'](backend)
daily = daily_scope['sample']()
np.testing.assert_array_equal(daily.prices('close'), [[1.00, 2.00], [1.02, 2.00], [1.05, 2.01]])
assert len(daily.fingerprint) == 64
engine = Backtest(daily, config=doribt.RunConfig(backend=backend))
x = doribt.StrategyInputs(engine)
def choose(x, *, topk):
    return x.close.rank().topk(topk).equal_weight(.5)
a = choose(x, topk=1)
assert len(list(engine.summarize_many({'one':a}))) == 1
study = engine.search(choose, params={'topk':[1,2]}, batch_size=1, holdout_days=1)
assert len(study.summary()) == 2 and study.holdout().trading_days == 1
assert study.rerun().run_info.fingerprint == study.best().account.run_fingerprint
report = x.close.returns().evaluate(horizons=[1], groups=2)
assert report.rank_ic()[1][-1] is None and len(report.compare(engine)) == 2
intraday_scope = {'__name__': 'installed_intraday'}
exec(compile(sys.argv[4], 'intraday_t.py', 'exec'), intraday_scope)
for mode, expected in [('t0', [1000,-1000,1000,-1000]), ('t1', [1000]),
                       ('inventory', [1000,-1000,1000]), ('native', [1000,-1000,1000,-1000])]:
    case = intraday_scope['run_case'](mode, backend, '5min')
    assert [f.quantity for f in case.fills] == expected
    assert len(case.run_info.to_dict()['data']['rule_provenance']['overrides']) == int(mode=='t0')
print('安装包验证通过：', doribt.__version__, backend)
"""


def check_wheel(wheel: Path, backend: str) -> None:
    wheel = wheel.resolve(strict=True)
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        if "doribt/py.typed" not in names or not any(
            n.endswith("/licenses/LICENSE") for n in names
        ):
            raise RuntimeError("Wheel must contain type marker and LICENSE")
        if any(n.startswith(("tests/", "data/", ".env", ".git/")) for n in names):
            raise RuntimeError("Unexpected development or data files in wheel")
        hashes = {
            n: hashlib.sha256(archive.read(n)).hexdigest() for n in names if n.startswith("doribt/")
        }
    with tempfile.TemporaryDirectory(prefix="doribt-wheel-") as temporary:
        requirements = Path(temporary) / "requirements.txt"
        export = ["uv", "export", "--locked", "--no-dev", "--no-emit-project"]
        if backend == "numba":
            export += ["--extra", "numba", "--extra", "plot"]
        subprocess.run(
            [*export, "--output-file", str(requirements)],
            cwd=ROOT,
            check=True,
            stdout=subprocess.DEVNULL,
        )
        package = str(wheel) + ("[numba,plot]" if backend == "numba" else "")
        subprocess.run(
            [
                "uv",
                "run",
                "--isolated",
                "--no-project",
                "--python",
                sys.executable,
                "--with",
                package,
                "--with-requirements",
                str(requirements),
                "python",
                "-I",
                "-X",
                "utf8",
                "-c",
                SMOKE,
                backend,
                json.dumps(hashes),
                (ROOT / "examples" / "quickstart.py").read_text(encoding="utf-8"),
                (ROOT / "examples" / "intraday_t.py").read_text(encoding="utf-8"),
                (ROOT / "examples" / "daily_arrays.py").read_text(encoding="utf-8"),
                str(ROOT / "examples" / "order_limits.py"),
            ],
            cwd=temporary,
            check=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--backend", choices=["python", "numba"], default="python")
    args = parser.parse_args()
    check_wheel(args.wheel, args.backend)


if __name__ == "__main__":
    main()
