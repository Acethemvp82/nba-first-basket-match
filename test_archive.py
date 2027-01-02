from copy import deepcopy
from datetime import datetime,timezone,timedelta
import unittest
from archive import snapshot,keep_pregame,settle
from test_model import fixture

class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime(2026,10,20,22,tzinfo=timezone.utc)
        self.row={'Game ID':'g','Team ID':'A','Player ID':'A2','Tip UTC':'2026-10-20T23:00Z'}
        self.record=snapshot([self.row],'Field goal',self.now)
    def test_only_latest_pregame_is_kept(self):
        saved=keep_pregame(None,self.record,self.now)
        self.assertIsNotNone(saved)
        later=snapshot([self.row],'Field goal',self.now+timedelta(minutes=5))
        self.assertEqual(keep_pregame(saved,later,self.now+timedelta(minutes=5)),later)
        self.assertEqual(keep_pregame(later,saved,self.now+timedelta(minutes=6)),later)
        self.assertEqual(keep_pregame(saved,later,self.now+timedelta(hours=2)),saved)
        self.assertIsNone(keep_pregame(None,later,self.now))
    def test_settlement_preserves_original_forecast(self):
        original=deepcopy(self.record)
        result=settle(self.record,fixture(),self.now+timedelta(hours=4))
        self.assertEqual(self.record,original)
        self.assertEqual(result['rows'],original['rows'])
        self.assertTrue(result['settled_rows'][0]['Game first hit'])
        self.assertEqual(len(result['pregame_sha256']),64)
        wrong=deepcopy(self.record);wrong['rows'][0]['Game ID']='other'
        with self.assertRaises(ValueError):settle(wrong,fixture(),self.now)
        late=deepcopy(self.record);late['created_at']='2026-10-21T01:00Z'
        with self.assertRaises(ValueError):settle(late,fixture(),self.now)

if __name__=='__main__':unittest.main()


class TrackingSummaryTests(unittest.TestCase):
    def record(self):
        rows=[{'Game ID':'g','Team ID':'A','Player ID':f'A{i}','Player':f'Player {i}',
               'Game first %':30-i,'Tip UTC':'2026-10-20T23:00Z','Overall Rank':i+2,
               'Team Rank':i,'Matchup':'A @ B','Lineup':'Projected','Shortlisted':i==1}
              for i in range(1,5)]
        r=snapshot(rows,'First points',datetime(2026,10,20,22,tzinfo=timezone.utc))
        r['settings']={'games':15}
        r['settled_rows']=[{**row,'Game first hit':row['Player ID']=='A2'} for row in rows]
        return r

    def test_summary_uses_saved_ranks_and_deduplicates(self):
        from archive import tracking_summary
        r=self.record();older=deepcopy(r);older['created_at']='2026-10-20T21:00Z'
        wrong=deepcopy(r);wrong['basis']='Field goal'
        rows=tracking_summary([r,older,wrong])
        self.assertEqual(len(rows),1)
        result=rows[0]
        self.assertEqual(result['First scorer'],'Player 2')
        self.assertEqual(result['Pregame game rank'],2)
        self.assertEqual(result['Pregame overall rank'],4)
        self.assertFalse(result['Top pick hit']);self.assertTrue(result['Top 3 hit'])
        self.assertFalse(result['Shortlist hit'])
        self.assertEqual(result['Lineup'],'Projected')

    def test_pending_unlisted_and_late_records(self):
        from archive import tracking_summary
        r=self.record();r.pop('settled_rows')
        row=tracking_summary([r])[0]
        self.assertEqual(row['Status'],'Pending');self.assertIsNone(row['Top pick hit'])
        r['settled_rows']=[{**x,'Game first hit':False} for x in r['rows']]
        r['first_scorer']={'Player':'Bench scorer'}
        row=tracking_summary([r])[0]
        self.assertEqual(row['First scorer'],'Bench scorer');self.assertIsNone(row['Pregame game rank'])
        r['created_at']='2026-10-21T00:00Z'
        self.assertEqual(tracking_summary([r]),[])


class LiveScorerTests(unittest.TestCase):
    def test_live_first_points_includes_ft_before_final(self):
        from archive import live_first_basket
        d=fixture();d['header']['competitions'][0]['status']['type']={'state':'in','completed':False}
        for p in d['plays']:
            if p['sequenceNumber']=='1':p.update({'homeScore':1,'awayScore':0})
        result=live_first_basket(d,'g')
        self.assertEqual(result['Player'],'A1');self.assertEqual(result['Method'],'Free throw')
        self.assertIsNone(live_first_basket(d,'wrong-game'))
        d['plays'][1]['homeScore']=5
        self.assertIsNone(live_first_basket(d,'g'))

    def test_no_score_and_incomplete_scoreboard_are_not_guessed(self):
        from archive import live_first_basket
        self.assertIsNone(live_first_basket(fixture(),'g'))
        d=fixture();d['plays']=[]
        self.assertIsNone(live_first_basket(d,'g'))

class WindowComparisonTests(unittest.TestCase):
    def test_unlisted_outcome_counts_in_probability_score(self):
        from archive import window_comparison
        now=datetime(2026,10,20,22,tzinfo=timezone.utc)
        row={'Game ID':'g','Team ID':'A','Player ID':'A2',
             'Tip UTC':'2026-10-20T23:00Z','Lineup':'Projected'}
        result=settle(snapshot([row],'First points',now),fixture(),now+timedelta(hours=4))
        result['window_forecasts']={str(w):{'players':{'A:A2':.75},'other':.25} for w in (5,10,15)}
        compare=window_comparison([result],'Projected')
        self.assertEqual(len(compare),3)
        self.assertEqual(compare[0]['Top 3 hits'],'0 / 1')
        self.assertAlmostEqual(compare[0]['Brier score'],1.125)
        result['window_forecasts'].pop('10')
        self.assertEqual(window_comparison([result],'Projected'),[])


class AvailabilityArchiveTests(unittest.TestCase):
    def test_new_out_status_invalidates_old_confirmed_preference(self):
        now=datetime(2027,1,1,20,tzinfo=timezone.utc)
        row={'Game ID':'g','Team ID':'A','Player ID':'A1','Tip UTC':'2027-01-01T23:00Z','Lineup':'Source confirmed'}
        previous=snapshot([row],'First points',now)
        candidate=snapshot([{**row,'Player ID':'A6','Lineup':'Projected','Unavailable player IDs':['A1']}],
                           'First points',now+timedelta(minutes=1))
        kept=keep_pregame(previous,candidate,now+timedelta(minutes=1),prefer_confirmed=True)
        self.assertEqual(kept,candidate)
        self.assertEqual(previous['rows'][0]['Player ID'],'A1')
