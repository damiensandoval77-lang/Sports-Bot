import unittest
from datetime import date,timedelta
import pandas as pd
from iphone_bot.nba_pregame_features import FEATURES,build_training_frame,predict_features


def fixture():
    rows=[]
    for season,year in [("2023-24",2023),("2024-25",2024)]:
        for team,offset in [("BOS",0),("NYK",18)]:
            for i in range(10):
                rows.append({"PLAYER_ID":1,"SEASON_ID":season,"TEAM_ABBREVIATION":team,
                    "GAME_DATE":(date(year,11,1)+timedelta(days=offset+i)).isoformat(),
                    "MATCHUP":team+" vs. LAL","MIN":2 if i==4 else 20+i,
                    "PTS":1 if i==4 else i+10,"REB":i%7,"AST":i%5,"FGA":i+8,"FG3A":i%4,"TOV":i%3})
    return pd.DataFrame(rows)


class PregameParityTests(unittest.TestCase):
    def test_vectorized_training_exactly_matches_live_history_with_season_and_team_resets(self):
        raw=fixture();training=build_training_frame(raw)
        self.assertEqual(len(training),20)
        for _,row in training.iterrows():
            prior=raw[(raw.SEASON_ID==row.SEASON_ID)&(raw.TEAM_ABBREVIATION==row.TEAM_ABBREVIATION)
                      &(pd.to_datetime(raw.GAME_DATE)<row.GAME_DATE)]
            history=[{**item,"date":item["GAME_DATE"]} for item in prior.to_dict("records")]
            actual=predict_features(history,row.GAME_DATE.date(),True)
            for feature in FEATURES:
                self.assertAlmostEqual(actual[feature],row[feature],places=10, msg=feature)

    def test_short_played_outcomes_are_retained_and_current_outcome_never_enters_its_features(self):
        raw=fixture();first=build_training_frame(raw)
        index=raw[(raw.SEASON_ID=="2024-25")&(raw.TEAM_ABBREVIATION=="NYK")].index[7]
        raw.loc[index,"PTS"]=1000;raw.loc[index,"MIN"]=2
        changed=build_training_frame(raw)
        event=pd.Timestamp(raw.loc[index,"GAME_DATE"])
        a=first[first.GAME_DATE==event].iloc[0];b=changed[changed.GAME_DATE==event].iloc[0]
        self.assertEqual(b.PTS,1000);self.assertEqual(b.MIN,2)
        for feature in FEATURES:self.assertEqual(a[feature],b[feature])

    def test_future_rows_and_target_day_rows_are_excluded_at_live_inference(self):
        rows=[{**row,"date":row["GAME_DATE"]} for row in fixture().iloc[:10].to_dict("records")]
        target=date(2023,11,8)
        self.assertEqual(predict_features(rows,target,False),predict_features(rows[:7],target,False))
        self.assertEqual(predict_features(rows,target,False)["GAMES_7D"],7)


if __name__=="__main__":unittest.main()
