"""Pure cricket transition: no database, network or wall-clock dependency."""
import random
from copy import deepcopy

TEAMS = {
    "Mumbai Meteors": ["Arjun Rao", "Dev Shah", "Kabir Mehta", "Rohan Iyer", "Neil Desai", "Aman Joshi", "Yash Patel", "Ishaan Roy", "Samir Das", "Ved Singh", "Avi Sen"],
    "Delhi Falcons": ["Aditya Malik", "Krish Verma", "Vihaan Gupta", "Rehan Khan", "Aryan Sethi", "Dhruv Batra", "Om Saxena", "Sahil Rana", "Rishi Jain", "Jay Bose", "Parth Gill"],
}
TEAM_NAMES = list(TEAMS)
OVERS = 20

def initial_state(cycle=1, innings=1, first_innings=None):
    batting = TEAM_NAMES[innings - 1]
    bowling = TEAM_NAMES[2 - innings]
    return {
        "cycle": cycle, "innings": innings, "batting_team": batting, "bowling_team": bowling,
        "runs": 0, "wickets": 0, "legal_balls": 0, "over_runs": 0,
        "striker": 0, "non_striker": 1, "next_batter": 2,
        "batters": {name: {"runs": 0, "balls": 0} for name in TEAMS[batting]},
        "first_innings": first_innings, "complete": False
    }

def scoreboard(state):
    balls = state["legal_balls"]
    return {
        "cycle": state["cycle"], "innings": state["innings"],
        "batting_team": state["batting_team"], "bowling_team": state["bowling_team"],
        "runs": state["runs"], "wickets": state["wickets"],
        "legal_balls": balls, "overs": f"{balls // 6}.{balls % 6}",
        "run_rate": round(state["runs"] * 6 / balls, 2) if balls else 0.0,
        "first_innings": state["first_innings"], "complete": state["complete"],
        "target": state["first_innings"] + 1 if state["first_innings"] is not None else None,
        "batters": deepcopy(state["batters"]),
    }

def transition(state, *, bat_runs=0, extra=None, wicket=False):
    """Return new state and immutable event fields. Wides/no-balls do not advance overs."""
    if bat_runs not in (0, 1, 2, 3, 4, 6) or extra not in (None, "wide", "no_ball"):
        raise ValueError("Invalid delivery")
    if (wicket and (extra or bat_runs)) or (extra == "wide" and bat_runs):
        raise ValueError("Unsupported dismissal or extra combination")
    state = deepcopy(state)
    if state["complete"]:
        if state["innings"] == 1:
            state = initial_state(state["cycle"], 2, state["runs"])
        else:
            state = initial_state(state["cycle"] + 1)
    names = TEAMS[state["batting_team"]]
    striker = names[state["striker"]]
    over = state["legal_balls"] // 6
    delivery = state["legal_balls"] % 6 + 1
    legal = extra is None
    runs = bat_runs + int(extra is not None)
    state["runs"] += runs
    state["over_runs"] += runs
    if extra != "wide":
        state["batters"][striker]["runs"] += bat_runs
        # No-ball faced counts toward batter balls, but never as a legal delivery.
        state["batters"][striker]["balls"] += 1
    if legal:
        state["legal_balls"] += 1
    if wicket:
        state["wickets"] += 1
        if state["next_batter"] < len(names):
            state["striker"] = state["next_batter"]
            state["next_batter"] += 1
    elif bat_runs % 2:
        state["striker"], state["non_striker"] = state["non_striker"], state["striker"]
    over_complete = legal and state["legal_balls"] % 6 == 0
    total_over_runs = state["over_runs"]
    if over_complete:
        state["over_runs"] = 0
        state["striker"], state["non_striker"] = state["non_striker"], state["striker"]
    state["complete"] = (
        state["legal_balls"] >= OVERS * 6 or state["wickets"] >= 10
        or (state["first_innings"] is not None and state["runs"] > state["first_innings"])
    )
    event = {
        "cycle": state["cycle"], "innings": state["innings"], "over": over, "ball": delivery,
        "batter": striker, "bowler": TEAMS[state["bowling_team"]][6 + over % 5],
        "runs": runs, "bat_runs": bat_runs, "extra": extra, "legal": legal, "wicket": wicket,
        "over_finished": over_complete or state["complete"], "over_runs": total_over_runs,
        "scoreboard": scoreboard(state),
    }
    return state, event

def sample_delivery():
    outcome = random.choices(["dot", "one", "two", "three", "four", "six", "wicket", "wide", "no_ball"],
                             weights=[25, 31, 12, 2, 16, 6, 5, 2, 1])[0]
    if outcome == "wicket":
        return {"wicket": True}
    if outcome in ("wide", "no_ball"):
        return {"extra": outcome}
    return {"bat_runs": {"dot": 0, "one": 1, "two": 2, "three": 3, "four": 4, "six": 6}[outcome]}
