import unittest
from ml_scanner import early_reversal as er


class TestEarlyReversal(unittest.TestCase):
    def test_active_dip_beats_pump(self):
        base = dict(discovery_change1h=80, discovery_volume5m_usd=50000,
                    discovery_buy5m=35, discovery_sell5m=15, discovery_quote_reserve_proxy=200)
        dip = er.discovery_rank(dict(base, discovery_change5m=-8), 75.699681)
        pump = er.discovery_rank(dict(base, discovery_change5m=20), 75.699681)
        self.assertGreater(dip['rank_stage_priority'], pump['rank_stage_priority'])
        self.assertGreater(dip['rank_score'], pump['rank_score'])
        self.assertEqual(pump['rank_components']['recovery'], 0)

    def test_rebound_penalty_monotonic(self):
        scores = [er.discovery_rank(dict(discovery_change1h=-40, discovery_change5m=x), 75.699681)['rank_score'] for x in (1, 5, 15)]
        self.assertGreater(scores[0], scores[1])
        self.assertGreater(scores[1], scores[2])

    def test_missing_not_confirmed(self):
        r = er.discovery_rank({}, 75.699681)
        self.assertEqual(r['rank_score'], 0)
        self.assertIn('m5', r['rank_missing'])
        self.assertEqual(er.watch_stage(r, 1000)[1], 1)
        self.assertIsNone(er.number(float('nan')))

    def evidence(self):
        return dict(timing_asof_utc='1970-01-01T00:15:00Z', timing_candle_status='CONTIGUOUS',
                    timing_dd15=.16, timing_seller_flag=True, timing_seller_ratio=.74,
                    timing_rising=True, timing_netflow_sol5m=1, timing_coverage='VERIFIED_WINDOW')

    def test_verified_seller_priority(self):
        r = self.evidence()
        self.assertEqual(er.watch_stage(r, 1000), ('SELLER_WEAKENING_OBSERVED', 5))
        self.assertEqual(er.watch_stage(dict(r, timing_seller_ratio=.75), 1000)[1], 4)
        self.assertEqual(er.watch_stage(dict(r, timing_netflow_sol5m=0), 1000)[1], 4)
        self.assertEqual(er.watch_stage(dict(r, timing_rising=False), 1000)[1], 4)

    def test_partial_and_stale_never_seller(self):
        r = self.evidence()
        self.assertEqual(er.watch_stage(dict(r, timing_observed_flow_status='CAPPED_PARTIAL'), 1000)[1], 4)
        self.assertEqual(er.watch_stage(dict(r, timing_coverage='UNVERIFIED'), 1000)[1], 4)
        self.assertEqual(er.watch_stage(r, 1200), ('STALE_CORRECTION_RECHECK', 3))
        self.assertEqual(er.watch_stage(r, 800)[1], 3)

    def test_latest_dd_overrides_historical(self):
        r = dict(self.evidence(), timing_dd15=.1184, pullback15m=.1622,
                 rank_stage='ACTIVE_CORRECTION_PROXY')
        self.assertEqual(er.watch_stage(r, 1000), ('RECOVERED_OR_SHALLOW', 1))

    def test_anchor_separate_and_invalid(self):
        r = dict(self.evidence(), timing_dd15=.10, status='WATCH_PROVISIONAL', anchor_status='PATH_NOT_CHECKED')
        self.assertEqual(er.watch_stage(r, 1000)[1], 1)
        self.assertEqual(er.refresh_priority(r, 1000)[0], 6)
        r['anchor_status'] = 'ANCHOR_INVALIDATED'
        self.assertEqual(er.refresh_priority(r, 1000)[0], 0)

    def test_proxy_and_unsupported(self):
        r = dict(rank_stage='ACTIVE_CORRECTION_PROXY')
        self.assertEqual(er.watch_stage(r, 1000), ('CORRECTION_PROXY_RECHECK', 3))
        self.assertEqual(er.watch_stage(dict(r, reason='unsupported pool program/layout'), 1000)[1], 0)
        self.assertEqual(er.watch_stage(dict(r, reason='reserve'), 1000)[1], 0)

    def test_age_cap_independent(self):
        r = dict(discovery_change5m=-5, discovery_change1h=50)
        self.assertEqual(er.discovery_rank(r, 75.699681), er.discovery_rank(dict(r, pair_created_ms=0, market_cap_usd=1e9), 75.699681))


if __name__ == '__main__':
    unittest.main()
