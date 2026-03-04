import sys
import json
from ortools.sat.python import cp_model

DAY_NAMES = ["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday"]

def main():

    input_data = json.load(sys.stdin)

    teachers = input_data["teachers"]
    subjects = input_data["subjects"]
    rooms = input_data["rooms"]

    days = input_data.get("days",5)
    periods = input_data.get("periodsPerDay",8)
    break_slots = set(input_data.get("breakSlots",[4]))

    model = cp_model.CpModel()

    T = len(teachers)
    S = len(subjects)
    R = len(rooms)

    x = {}

    # -------------------------
    # Decision variables
    # -------------------------

    for t in range(T):
        for s in range(S):
            for r in range(R):
                for d in range(days):
                    for p in range(periods):

                        if p in break_slots:
                            continue

                        x[(t,s,r,d,p)] = model.NewBoolVar(f"x_{t}_{s}_{r}_{d}_{p}")

    # -------------------------
    # Teacher clash
    # -------------------------

    for t in range(T):
        for d in range(days):
            for p in range(periods):

                if p in break_slots:
                    continue

                vars = []

                for s in range(S):
                    for r in range(R):
                        if (t,s,r,d,p) in x:
                            vars.append(x[(t,s,r,d,p)])

                if vars:
                    model.Add(sum(vars) <= 1)

    # -------------------------
    # Room clash
    # -------------------------

    for r in range(R):
        for d in range(days):
            for p in range(periods):

                if p in break_slots:
                    continue

                vars = []

                for t in range(T):
                    for s in range(S):
                        if (t,s,r,d,p) in x:
                            vars.append(x[(t,s,r,d,p)])

                if vars:
                    model.Add(sum(vars) <= 1)

    # -------------------------
    # Subject weekly hours
    # -------------------------

    for s in range(S):

        weekly = subjects[s].get("weeklyHours",3)

        vars = []

        for t in range(T):
            for r in range(R):
                for d in range(days):
                    for p in range(periods):

                        if (t,s,r,d,p) in x:
                            vars.append(x[(t,s,r,d,p)])

        model.Add(sum(vars) == weekly)

    # -------------------------
    # Teacher subject compatibility
    # -------------------------

    for t in range(T):

        allowed = set()

        for sub in teachers[t].get("subjects",[]):
            allowed.add(str(sub["subjectId"]))

        for s in range(S):

            if str(subjects[s]["id"]) not in allowed:

                for r in range(R):
                    for d in range(days):
                        for p in range(periods):

                            if (t,s,r,d,p) in x:
                                model.Add(x[(t,s,r,d,p)] == 0)

    # -------------------------
    # Lab constraint
    # -------------------------

    for s in range(S):

        if subjects[s].get("requiresLab", False):

            duration = subjects[s].get("labDuration",2)

            # labs only in lab rooms
            for r in range(R):

                if rooms[r]["type"].lower() != "lab":

                    for t in range(T):
                        for d in range(days):
                            for p in range(periods):

                                if (t,s,r,d,p) in x:
                                    model.Add(x[(t,s,r,d,p)] == 0)

            # enforce consecutive slots
            for t in range(T):
                for r in range(R):
                    for d in range(days):
                        for p in range(periods-duration+1):

                            block = []
                            valid = True

                            for i in range(duration):

                                key = (t,s,r,d,p+i)

                                if key not in x:
                                    valid = False
                                    break

                                block.append(x[key])

                            if valid:
                                for i in range(1,duration):
                                    model.Add(block[0] <= block[i])

    # -------------------------
    # Theory subjects cannot use labs
    # -------------------------

    for s in range(S):

        if not subjects[s].get("requiresLab", False):

            for r in range(R):

                if rooms[r]["type"].lower() == "lab":

                    for t in range(T):
                        for d in range(days):
                            for p in range(periods):

                                if (t,s,r,d,p) in x:
                                    model.Add(x[(t,s,r,d,p)] == 0)

    # -------------------------
    # Teacher max hours per day
    # -------------------------

    for t in range(T):

        maxh = teachers[t].get("maxHoursPerDay",6)

        for d in range(days):

            vars = []

            for s in range(S):
                for r in range(R):
                    for p in range(periods):

                        if (t,s,r,d,p) in x:
                            vars.append(x[(t,s,r,d,p)])

            if vars:
                model.Add(sum(vars) <= maxh)

    # -------------------------
    # Teacher availability
    # -------------------------

    DAY_MAP = {d:i for i,d in enumerate(DAY_NAMES)}

    for t in range(T):

        allowed = set()

        for item in teachers[t].get("availability",[]):

            day = DAY_MAP.get(item["day"])

            for slot in item["slots"]:
                allowed.add((day,int(slot)))

        if allowed:

            for s in range(S):
                for r in range(R):
                    for d in range(days):
                        for p in range(periods):

                            if (t,s,r,d,p) in x and (d,p) not in allowed:
                                model.Add(x[(t,s,r,d,p)] == 0)

    # -------------------------
    # Objective (spread lectures)
    # -------------------------

    penalties = []

    for s in range(S):

        day_vars = []

        for d in range(days):

            var = model.NewBoolVar(f"subject_{s}_day_{d}")

            entries = []

            for t in range(T):
                for r in range(R):
                    for p in range(periods):

                        if (t,s,r,d,p) in x:
                            entries.append(x[(t,s,r,d,p)])

            if entries:

                model.Add(sum(entries) > 0).OnlyEnforceIf(var)
                model.Add(sum(entries) == 0).OnlyEnforceIf(var.Not())

            day_vars.append(var)

        penalties.append(sum(day_vars))

    model.Maximize(sum(penalties))

    # -------------------------
    # Solve
    # -------------------------

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 30

    status = solver.Solve(model)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):

        print(json.dumps({
            "timetable":[],
            "conflicts":["No feasible solution"],
            "score":0
        }))
        return

    timetable = []

    for (t,s,r,d,p),var in x.items():

        if solver.Value(var)==1:

            timetable.append({
                "teacherId":teachers[t]["id"],
                "subjectId":subjects[s]["id"],
                "roomId":rooms[r]["id"],
                "day":DAY_NAMES[d],
                "slot":p
            })

    print(json.dumps({
        "timetable":timetable,
        "conflicts":[],
        "score":solver.ObjectiveValue()
    }))


if __name__=="__main__":
    main()