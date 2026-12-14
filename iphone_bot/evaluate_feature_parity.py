"""Compare a fixed train/live parity repair with the existing trained models.

No hyperparameter search. The original model's pre-existing chronological
cutoff determines both training and evaluation. These historical seasons have
been inspected in previous research: this is not untouched prospective proof.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

try:
    from .nba_pregame_features import FEATURES,SCHEMA,build_training_frame
except ImportError:
    from nba_pregame_features import FEATURES,SCHEMA,build_training_frame

ROOT = Path(__file__).resolve().parents[1]
STATS = ("PTS", "REB", "AST", "PRA")


def interval(delta, dates):
    grouped = pd.DataFrame({"delta":delta,"date":dates}).groupby("date")["delta"].agg(["sum","count"])
    rng = np.random.default_rng(20261214)
    picks = rng.integers(0,len(grouped),size=(2000,len(grouped)))
    draws = grouped["sum"].to_numpy()[picks].sum(axis=1)/grouped["count"].to_numpy()[picks].sum(axis=1)
    return [float(value) for value in np.quantile(draws,[.025,.975])]


def main():
    source=ROOT/"data/nba/raw/raw_game_logs.csv"
    raw=pd.read_csv(source,low_memory=False)
    data=build_training_frame(raw)
    # Reconstruct the old implementation, so this evaluation remains
    # reproducible after the production trainer is repaired.
    legacy=pd.read_csv(ROOT/"data/nba/processed/training_dataset.csv",low_memory=False)
    legacy["GAME_DATE"]=pd.to_datetime(legacy["GAME_DATE"],errors="raise")
    legacy=legacy.sort_values(["GAME_DATE","PLAYER_ID"]).reset_index(drop=True)
    dates=legacy["GAME_DATE"].drop_duplicates().sort_values().to_numpy()
    cutoff=pd.Timestamp(dates[int(len(dates)*.8)])
    legacy_train=legacy["GAME_DATE"]<cutoff
    legacy_x=legacy[list(FEATURES)].apply(pd.to_numeric,errors="coerce")
    legacy_x=legacy_x.fillna(legacy_x.loc[legacy_train].median().fillna(0)).replace([np.inf,-np.inf],0)
    training=data["GAME_DATE"]<cutoff
    testing=~training
    x=data[list(FEATURES)]
    metrics={}
    with threadpool_limits(limits=2):
        for stat in STATS:
            baseline=HistGradientBoostingRegressor(max_iter=180,max_leaf_nodes=21,max_depth=5,
                min_samples_leaf=65,learning_rate=.055,l2_regularization=4,early_stopping=False,random_state=42)
            baseline.fit(legacy_x.loc[legacy_train],legacy.loc[legacy_train,stat])
            old=np.maximum(0,baseline.predict(x.loc[testing]))
            candidate=HistGradientBoostingRegressor(max_iter=180,max_leaf_nodes=21,max_depth=5,
                min_samples_leaf=65,learning_rate=.055,l2_regularization=4,early_stopping=False,random_state=42)
            candidate.fit(x.loc[training],data.loc[training,stat])
            new=np.maximum(0,candidate.predict(x.loc[testing]))
            actual=data.loc[testing,stat].to_numpy()
            old_error=np.abs(old-actual);new_error=np.abs(new-actual)
            delta=new_error-old_error
            ci=interval(delta,data.loc[testing,"GAME_DATE"].to_numpy())
            metric={"n":len(actual),"dates":int(data.loc[testing,"GAME_DATE"].nunique()),
                "legacy_live_feature_mae":float(old_error.mean()),"candidate_mae":float(new_error.mean()),
                "mae_delta":float(delta.mean()),"date_clustered_delta_ci95":ci,
                "legacy_bias":float((old-actual).mean()),"candidate_bias":float((new-actual).mean()),
                "accepted_by_predeclared_gate":bool(ci[1]<0),
                "by_observed_minutes":{},"by_pregame_minutes":{}}
            minutes=data.loc[testing,"MIN"].to_numpy()
            for name,mask in {"under10":minutes<10,"10_to24":(minutes>=10)&(minutes<24),"24plus":minutes>=24}.items():
                metric["by_observed_minutes"][name]={"n":int(mask.sum()),"legacy_mae":float(old_error[mask].mean()),
                    "candidate_mae":float(new_error[mask].mean()),"mae_delta":float(delta[mask].mean())}
            prior_minutes=x.loc[testing,"MIN_L10"].to_numpy()
            for name,mask in {"under15":prior_minutes<15,"15_to24":(prior_minutes>=15)&(prior_minutes<24),"24plus":prior_minutes>=24}.items():
                metric["by_pregame_minutes"][name]={"n":int(mask.sum()),"legacy_mae":float(old_error[mask].mean()),
                    "candidate_mae":float(new_error[mask].mean()),"mae_delta":float(delta[mask].mean()),
                    "date_clustered_delta_ci95":interval(delta[mask],data.loc[testing,"GAME_DATE"].to_numpy()[mask])}
            metrics[stat]=metric
            print(stat,json.dumps(metric),flush=True)
    result={"status":"RETROSPECTIVE_TRAIN_LIVE_FEATURE_PARITY_EVALUATION","generated_at":datetime.now(timezone.utc).isoformat(),
        "candidate_schema":SCHEMA,"historical_source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
        "training_before":str(cutoff.date()),"holdout_from":str(data.loc[testing,"GAME_DATE"].min().date()),
        "holdout_through":str(data.loc[testing,"GAME_DATE"].max().date()),"train_rows":int(training.sum()),
        "holdout_rows":int(testing.sum()),"metrics":metrics,"calibrated":False,
        "prospective_accuracy_improvement_verified":False,"production_modified":False,
        "gate":"Fixed candidate, fixed original date cutoff, identical held-out cohort; upper95% date-clustered MAE delta below zero for each promoted market.",
        "changes":["Same prior-only rolling and schedule features during fitting and inference.",
            "Same player/team/season history available to the live publisher.",
            "All observed played games with at least one minute; no selection on target minutes>=10."],
        "limitations":["Previously inspected historical archive, not an untouched confirmation sample.",
            "Conditional on playing; verified DNPs remain void.","No real-line probability, betting edge or future accuracy claim.",
            "Improvement is concentrated in lower-minute players. Pregame MIN_L10>=24 has no clear PTS/PRA improvement and small REB/AST MAE increases (0.00735/0.00497).",
            "Players who ultimately played at least24minutes have small retrospective MAE increases in every market; actual minutes are not available to select a pregame cohort.",
            "Opponent, official injury and usage-role upgrades require separate pregame evidence and validation."]}
    (ROOT/"docs/nba_feature_parity_validation.json").write_text(json.dumps(result,indent=2)+"\n")


if __name__=="__main__":main()
