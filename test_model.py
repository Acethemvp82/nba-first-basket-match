import unittest
from copy import deepcopy
from datetime import datetime, timezone
from model import utc, parse_game, forecast, prior_events, implied, opening_context, shot_adjustment, position_profile, basket_adjustment, rank_reason, select_shortlist, source_starters, shot_type, tip_conversion, jumper_records, shot_style, position_summary

def fixture():
    def play(seq,team,pid,made,points,typ='shot'):
        return {'sequenceNumber':str(seq),'team':{'id':team},'participants':[{'athlete':{'id':pid}}],
                'shootingPlay':True,'pointsAttempted':points,'scoreValue':points if made else 0,
                'scoringPlay':made,'period':{'number':1},'clock':{'displayValue':'11:30'}}
    return {'header':{'competitions':[{'id':'g','date':'2026-10-20T23:00Z','status':{'type':{'completed':True}},
              'competitors':[{'team':{'id':t}} for t in ['A','B']]}]},
            'plays':[play(4,'B','B1',True,2),play(1,'A','A1',True,1),play(3,'A','A2',True,2),play(2,'B','B2',False,3)],
            'boxscore':{'players':[{'team':{'id':t},'statistics':[{'athletes':[
                {'athlete':{'id':t+str(i),'displayName':t+str(i)},'starter':True} for i in range(1,6)]}]} for t in ['A','B']]}}

class ModelTests(unittest.TestCase):
    def test_tip_conversion_denominator_and_settlement_basis(self):
        g=parse_game(fixture(),'Field goal');g['tip_winner']='A'
        other=deepcopy(g);other['tip_winner']='B'
        missing=deepcopy(g);missing['tip_winner']=None
        c=tip_conversion([g,other,missing],'A')
        self.assertEqual((c['fg_hits'],c['fg_n'],c['points_hits'],c['points_n']),(1,1,1,1))
        self.assertEqual(g['global_first_points'],('A','A1'))
        self.assertEqual(g['global_first_fg'],('A','A2'))
    def test_shot_style_and_ties(self):
        g=parse_game(fixture())
        self.assertEqual(g['opening_types']['B']['type'],'3PT')
        g['opening_types']['A']={'player':'A2','type':'Layup'}
        g['first_fg_types']['A']={'player':'A2','type':'Layup'}
        style=shot_style([g]*3,[g]*5,'A','B','A2')
        self.assertEqual((style['player_count'],style['player_n'],style['allowed_count'],style['allowed_n']),(3,3,5,5))
        self.assertIn('3/3',style['note'])
        other=deepcopy(g);other['opening_types']['A']['type']='Dunk'
        self.assertIsNone(shot_style([g,other],[g]*5,'A','B','A2')['style'])
        self.assertIn('No clear',position_summary({'n':4,'counts':{'G':2,'C':2}}))
        self.assertIsNone(shot_type({'shootingPlay':True,'pointsAttempted':2,'text':'unclassified'}))
    def shortlist_row(self,game='1',player='1',chance=15):
        return {'Game ID':game,'Player ID':player,'Lineup':'Source confirmed','Tip UTC':'2026-10-30T23:00Z','Sample':8,'Opponent sample':8,'Starts':5,'Early FGA':9,'Opening shot %':25,'Team first hits':2,'Game first %':chance}
    def test_current_source_starters_require_exact_pregame(self):
        d=fixture();comp=d['header']['competitions'][0]
        roster={f'A{i}':{} for i in range(1,7)}
        tip=comp['date']
        self.assertEqual(source_starters(d,'g','A',roster,tip),[])
        comp['status']['type']={'state':'pre','completed':False}
        self.assertEqual(len(source_starters(d,'g','A',roster,tip)),5)
        self.assertEqual(source_starters(d,'other','A',roster,tip),[])
        self.assertEqual(source_starters(d,'g','A',roster,'2026-10-21T23:00Z'),[])
        self.assertEqual(source_starters(d,'g','A',{'A1':{}},tip),[])
        athletes=d['boxscore']['players'][0]['statistics'][0]['athletes']
        athletes[0]['didNotPlay']=True
        self.assertEqual(source_starters(d,'g','A',roster,tip),[])
        athletes[0]['didNotPlay']=False;athletes[0]['starter']=False
        self.assertEqual(source_starters(d,'g','A',roster,tip),[])
        self.assertEqual(source_starters({},'g','A',roster,tip),[])
    def test_shortlist_distinct_games_and_best_candidate(self):
        now=datetime(2026,10,29,tzinfo=timezone.utc)
        rows=[self.shortlist_row(str(i),str(i),10+i) for i in range(6)]
        rows.append(self.shortlist_row('5','alternate',25))
        selected=select_shortlist(rows,now)
        self.assertEqual(len(selected),4)
        self.assertEqual(len({r['Game ID'] for r in selected}),4)
        self.assertEqual(selected[0]['Player ID'],'alternate')
        self.assertNotIn('Shortlisted',rows[0])
    def test_shortlist_withholds_weak_unconfirmed_and_started(self):
        now=datetime(2026,10,29,tzinfo=timezone.utc)
        for key,bad in [('Lineup','Projected'),('Sample',4),('Opponent sample',4),('Starts',2),('Early FGA',2),('Opening shot %',0),('Team first hits',0),('Tip UTC','2026-10-29T00:00Z')]:
            with self.subTest(key=key):
                row=self.shortlist_row();row[key]=bad
                self.assertEqual(select_shortlist([row],now),[])
        self.assertEqual(len(select_shortlist([self.shortlist_row()],now)),1)
        self.assertEqual(select_shortlist([{}],now),[])
    def test_basket_allowance_uses_made_fg_not_attempt_or_ft(self):
        d=fixture()
        for block in d['boxscore']['players']:
            for i,a in enumerate(block['statistics'][0]['athletes']):a['athlete']['position']={'abbreviation':['G','G','F','F','C'][i]}
        # A1's free throw, B2's missed three, A2's made two, B1's made two.
        # Make A2 a center so A's first points and made-FG positions differ.
        d['boxscore']['players'][0]['statistics'][0]['athletes'][1]['athlete']['position']['abbreviation']='C'
        g=parse_game(d,'First points')
        self.assertEqual(g['first']['A'],'A1')
        self.assertEqual(g['first_fg']['A'],'A2')
        allowed=position_profile([g]*10,'B',allowed=True,event='first_fg')
        self.assertEqual(allowed['counts'],{'C':10})
        ctx=opening_context({'A':[g]*10,'B':[g]*10})
        self.assertEqual(basket_adjustment(ctx['A'],'C'),(1.15,'Favorable'))
        small=opening_context({'A':[g]*4,'B':[g]*4})
        self.assertEqual(basket_adjustment(small['A'],'C'),(1.0,'Limited data'))
        self.assertEqual(basket_adjustment(ctx['A'],'G-F'),(1.0,'Limited data'))
        selected={t:sorted(g['starters'][t]) for t in ['A','B']}
        rows,res=forecast({'A':[g]*10,'B':[g]*10},selected,g['rosters'])
        self.assertAlmostEqual(sum(r['Game first %']/100 for r in rows)+sum(res.values()),1)
        row=next(r for r in rows if r['Player ID']=='A2')
        self.assertEqual(row['Opponent first FG position hits'],10)
        self.assertEqual(row['Opponent first FG position %'],100)
    def test_reason_reports_counts_and_limitations(self):
        reason=rank_reason(1,2,2,'Limited data','Limited data')
        self.assertIn('Opening shots 1/2',reason)
        self.assertIn('insufficient data',reason)
        self.assertIn('Limited history',reason)
        reason=rank_reason(6,20,18,'Favorable','Tougher')
        self.assertIn('Basket matchup: tougher',reason)
        self.assertIn('Shot matchup: favorable',reason)
        self.assertNotIn('Limited history',reason)
    def test_tip_requires_explicit_opening_recipient(self):
        d=fixture();jump={'sequenceNumber':'0','period':{'number':1},'clock':{'displayValue':'12:00'},'type':{'text':'Jumpball'},'team':{'id':'B'},'participants':[{'athlete':{'id':p}} for p in ['A1','B1','A3']],'text':'A1 vs. B1 (A3 gains possession)'}
        d['plays'].append(jump)
        self.assertEqual(parse_game(d)['tip_winner'],'A')
        self.assertEqual(parse_game(d)['jumpers'],{'A':'A1','B':'B1'})
        self.assertEqual(jumper_records([parse_game(d)],'A')[0]['Tip wins'],1)
        jump['text']='Unclear possession'
        self.assertIsNone(parse_game(d)['tip_winner'])
        jump['text']='A1 vs. B1 (A3 gains possession)';jump['clock']['displayValue']='6:00'
        self.assertIsNone(parse_game(d)['tip_winner'])
    def test_position_opponent_direction_and_adjustment(self):
        g=parse_game(fixture())
        for t in ['A','B']:
            for i,p in enumerate(g['rosters'][t]):g['rosters'][t][p]['position']=['G','G','F','F','C'][i]
        g['attempts']={'A':'A1','B':'B5'};g['tip_winner']='A'
        own=position_profile([g]*10,'A');allowed=position_profile([g]*10,'B',allowed=True)
        self.assertEqual(own['rates'],allowed['rates'])
        context=opening_context({'A':[g]*10,'B':[g]*10})
        self.assertEqual(shot_adjustment(context['A'],'G'),(1.15,'Favorable'))
        self.assertEqual(shot_adjustment(context['A'],'C'),(.85,'Tougher'))
        self.assertEqual(shot_adjustment(context['A'],'G-F'),(1.0,'Limited data'))
        self.assertAlmostEqual(context['A']['tip_chance']+context['B']['tip_chance'],1)
        self.assertGreater(context['A']['tip_chance'],.5)
        selected={t:sorted(g['starters'][t]) for t in ['A','B']}
        rows,res=forecast({'A':[g]*10,'B':[g]*10},selected,g['rosters'])
        self.assertAlmostEqual(sum(r['Game first %']/100 for r in rows)+sum(res.values()),1)
        small=opening_context({'A':[g]*4,'B':[g]*4})
        self.assertEqual(shot_adjustment(small['A'],'G'),(1.0,'Limited data'))
        self.assertIsNone(small['A']['tip_chance'])
    def test_unknown_positions_are_not_invented(self):
        g=parse_game(fixture());p=position_profile([g],'A')
        self.assertEqual(p['n'],0)
        self.assertTrue(all(v is None for v in p['rates'].values()))
    def test_free_throw_and_order(self):
        d=fixture()
        fg=parse_game(d);points=parse_game(d,'First points')
        self.assertEqual(fg['global_first'],('A','A2'))
        self.assertEqual(points['global_first'],('A','A1'))
        self.assertEqual(fg['attempts']['B'],'B2')
    def test_withhold_missing_or_nonfinal(self):
        d=fixture();d['plays']=[]
        with self.assertRaises(ValueError):parse_game(d)
    def test_fractional_clock(self):
        d=fixture();late=deepcopy(d['plays'][0]);late['sequenceNumber']='500';late['clock']['displayValue']='50.4';d['plays'].append(late)
        self.assertEqual(parse_game(d)['early'][('B','B1')],[1,1])
        d=fixture();d['header']['competitions'][0]['status']['type']['completed']=False
        with self.assertRaises(ValueError):parse_game(d)
    def test_probability_mass_and_sample(self):
        g=parse_game(fixture());hist={t:[g] for t in ['A','B']}
        selected={t:sorted(g['starters'][t]) for t in hist}
        rows,other=forecast(hist,selected,g['rosters'])
        self.assertAlmostEqual(sum(r['Game first %']/100 for r in rows)+sum(other.values()),1)
        for t in hist:self.assertLess(sum(r['Team first %'] for r in rows if r['Team ID']==t),100)
        self.assertTrue(all(r['Sample status']=='Limited' for r in rows))
        self.assertTrue(all(0<r['Game first %']<100 for r in rows))
    def test_starters_validation(self):
        g=parse_game(fixture())
        with self.assertRaises(ValueError):forecast({'A':[g],'B':[g]},{'A':['A1'],'B':['B1']},g['rosters'])
    def test_strict_pregame_cutoff(self):
        def event(id,date,complete=True):return {'id':id,'date':date,'competitions':[{'status':{'type':{'completed':complete}}}]}
        es=[event('past','2026-10-20T23:00Z'),event('same','2026-10-21T23:00Z'),event('future','2026-10-22T23:00Z'),event('unfinished','2026-10-19T23:00Z',False)]
        self.assertEqual([e['id'] for e in prior_events(es,datetime(2026,10,21,23,tzinfo=timezone.utc),20)],['past'])
    def test_odds(self):
        self.assertAlmostEqual(implied(600),1/7)
        self.assertAlmostEqual(implied(-150),.6)
        with self.assertRaises(ValueError):implied(50)

if __name__=='__main__':unittest.main()


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        from datetime import timedelta
        self.now=datetime.now(timezone.utc)
        self.event={'id':'g','date':(self.now+timedelta(hours=1)).isoformat()}
        self.roster={'athletes':[{'id':'A'+str(i),'displayName':'Player '+str(i),'position':{'abbreviation':'G'}}
                                  for i in range(1,7)]}
        self.feed={'timestamp':self.now.isoformat(),'injuries':[]}
        self.summary=fixture();self.summary['header']['competitions'][0].update(
            {'id':'g','date':self.event['date'],'status':{'type':{'state':'pre'}}})
        self.games=[parse_game(fixture())]
        old=deepcopy(self.games[0]);old['starters']['A']={'A2','A3','A4','A5','A6'}
        self.games.append(old)

    def select(self):
        from model import available_lineup
        return available_lineup(self.event,'A',self.games,self.summary,self.roster,self.feed,self.now)

    def test_out_link_identity_and_supported_replacement(self):
        self.feed['injuries']=[{'id':'A','injuries':[{'id':'999','status':'Out','athlete':{
            'links':[{'href':'https://www.espn.com/nba/player/_/id/A1/player'}]}}]}]
        # Use numeric athlete IDs as in ESPN, keeping injury ID unrelated.
        self.roster['athletes'][0]['id']='123'
        for g in self.games:
            if 'A1' in g['starters']['A']:g['starters']['A'].remove('A1');g['starters']['A'].add('123')
        self.feed['injuries'][0]['injuries'][0]['athlete']['links'][0]['href']='https://www.espn.com/nba/player/_/id/123/player'
        roster,confirmed,players=self.select()
        self.assertEqual(roster['123']['Availability'],'Out')
        self.assertNotIn('123',players);self.assertIn('A6',players)
        self.assertFalse(confirmed);self.assertEqual(len(players),5)

    def test_roster_out_and_doubtful_override_explicit_starter(self):
        self.roster['athletes'][0]['injuries']=[{'status':'Out'}]
        roster,confirmed,players=self.select()
        self.assertFalse(confirmed);self.assertNotIn('A1',players)
        self.roster['athletes'][0]['injuries']=[{'status':'Doubtful'}]
        self.assertNotIn('A1',self.select()[2])
        self.roster['athletes'][0]['injuries']=[{'status':'Suspension'}]
        self.assertNotIn('A1',self.select()[2])

    def test_questionable_is_flagged_and_not_shortlisted(self):
        from model import select_shortlist
        self.feed['injuries']=[{'id':'A','injuries':[{'athlete':{'id':'A1'},'status':'Day-To-Day',
                                                   'details':{'fantasyStatus':{'description':'GTD'}}}]}]
        roster,confirmed,players=self.select()
        self.assertIn('A1',players)
        self.assertEqual(roster['A1']['Availability'],'Day-to-day')
        r=ModelTests().shortlist_row()
        r['Availability']=roster['A1']['Availability']
        self.assertEqual(select_shortlist([r],utc('2026-10-30T20:00Z')),[])

    def test_newer_report_and_wrong_team_scope(self):
        from datetime import timedelta
        self.roster['athletes'][0]['injuries']=[{'status':'Out','date':(self.now-timedelta(days=3)).isoformat()}]
        self.feed['injuries']=[{'id':'A','injuries':[{'athlete':{'id':'A1'},'status':'Available',
                                                   'date':self.now.isoformat()}]}]
        self.assertEqual(self.select()[0]['A1']['Availability'],'No injury listed')
        self.roster['athletes'][0]['injuries']=[]
        self.feed['injuries'][0]['id']='B'
        self.feed['injuries'][0]['injuries'][0]['status']='Out'
        self.assertEqual(self.select()[0]['A1']['Availability'],'No injury listed')

    def test_feed_failure_or_stale_is_not_clearance(self):
        from datetime import timedelta
        self.feed={}
        with self.assertRaises(ValueError):self.select()
        self.feed={'timestamp':(self.now-timedelta(hours=1)).isoformat(),'injuries':[]}
        with self.assertRaises(ValueError):self.select()

    def test_active_false_is_not_an_injury_and_no_bench_guess(self):
        for block in self.summary['boxscore']['players']:
            for group in block['statistics']:
                for a in group['athletes']:a['active']=False
        self.assertEqual(len(self.select()[1]),5)
        self.games=self.games[:1]
        self.roster['athletes'][0]['injuries']=[{'status':'Out'}]
        self.assertEqual(len(self.select()[2]),4)
