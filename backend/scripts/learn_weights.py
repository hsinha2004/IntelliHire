"""Works out from recruiters' decisions how much each part of the match score should count, and prints it. It changes nothing:
to use the result, copy the line into WEIGHTS (nlp.py), raise SCORE_VERSION and CACHE_VERSION, and deploy.
Server:  docker exec intellihire-backend-1 python -m scripts.learn_weights < /dev/null

It compares shortlisted and accepted applicants with rejected ones of the same job. It reads only the points of their scores:
no names, no resume text. The privacy page promises that, and that nothing decided before LEARN_FROM is used."""
from datetime import datetime

import numpy as np
from scipy.optimize import minimize, minimize_scalar

LEARN_FROM = datetime(2026, 12, 25)  # the first day after the privacy page said so
PARTS = ("skills", "fit", "title", "level", "years")
# Below these, a few people's taste would decide for everybody.
MIN_DECISIONS, MIN_JOBS, MIN_RECRUITERS = 200, 20, 5
MIN_GAIN = 0.01  # of all comparisons put in the right order; less is chance


def comparisons(X, y, job):
    """X of a better applicant minus X of a worse one, for every such two of the same job, and how much each counts."""
    diffs, counts = [], []
    for j in np.unique(job):
        x, t = X[job == j], y[job == j]
        d = [x[a] - x[b] for a in range(len(t)) for b in range(len(t)) if t[a] > t[b]]
        diffs += d
        counts += [max(1, len(d)) ** -0.5] * len(d)  # a job with 200 applicants says more than one with 5, not 1,000 times more
    return np.array(diffs).reshape(-1, X.shape[1]), np.array(counts)


def learn(X, y, job, start, pull=0.01):
    """The weights (never negative) that best put better applicants above worse ones, kept near `start` when there is little to learn from."""
    d, c = comparisons(X, y, job)
    c, size = c / c.sum(), d.std(0) + 1e-9
    d = d / size  # so that points out of 100 and shares of 1 are learned from alike
    near = np.asarray(start, float) * size
    # only how the start weights compare to each other matters, so first the one scale at which they explain the choices best
    near = near * minimize_scalar(lambda a: c @ np.logaddexp(0, -a * (d @ near)), bounds=(0, 20 / (np.abs(d @ near).max() + 1e-9)), method="bounded").x

    def loss(w):
        z = d @ w
        return c @ np.logaddexp(0, -z) + pull * (w - near) @ (w - near), -(c / (1 + np.exp(z))) @ d + 2 * pull * (w - near)
    return minimize(loss, near, jac=True, bounds=[(0, None)] * len(near)).x / size


def in_order(X, y, job, w):
    """Share of the comparisons that these weights put in the right order; every job counts the same."""
    shares = []
    for j in np.unique(job):
        d, _ = comparisons(X[job == j], y[job == j], job[job == j])
        if len(d):
            shares.append(((d @ w > 0) + 0.5 * (d @ w == 0)).mean())
    return float(np.mean(shares))


def tried_on_others(X, y, job, start, folds=5):
    """in_order of learned weights and of `start`, on jobs that were not learned from."""
    names = np.unique(job)
    learned, now = [], []
    for k in range(folds):
        held = np.isin(job, names[k::folds])
        if len(comparisons(X[held], y[held], job[held])[0]):
            learned.append(in_order(X[held], y[held], job[held], learn(X[~held], y[~held], job[~held], start)))
            now.append(in_order(X[held], y[held], job[held], start))
    return float(np.mean(learned)), float(np.mean(now))


def decisions():
    """(points of each part, 1 for shortlisted or accepted and 0 for rejected, job, recruiter) of every decision that may be used."""
    from core import jobs_collection, resumes_collection
    from routes.applications import stored_score
    jobs = {str(j["_id"]): j for j in jobs_collection.find()}
    rows = []
    # CVs a recruiter uploaded are left out: those people have no account, so they never saw the privacy page.
    for r in resumes_collection.find({"application_status": {"$exists": True}, "user_id": {"$ne": "recruiter_upload"}}, {"live_job_cache": 0}):
        for job_id, status in r["application_status"].items():
            if job_id not in jobs or job_id not in r.get("applied_jobs", []) or status == "pending":  # a withdrawn one may have moved to another CV
                continue
            if (r.get("status_at", {}).get(job_id) or datetime.min) < LEARN_FROM:
                continue
            parts = stored_score(r, jobs[job_id]).get("parts") or {}
            if "skills" in parts:  # not a job scored on its text alone
                rows.append(([parts.get(p, 0) for p in PARTS], int(status != "rejected"), job_id, jobs[job_id].get("recruiter_id")))
    return rows


def main() -> str:
    from nlp import WEIGHTS
    rows = decisions()
    both = {j for j in {r[2] for r in rows} if len({r[1] for r in rows if r[2] == j}) == 2}
    rows = [r for r in rows if r[2] in both]  # a job where everyone was rejected shows no preference
    have = (len(rows), len(both), len({r[3] for r in rows}))
    need = (MIN_DECISIONS, MIN_JOBS, MIN_RECRUITERS)
    if any(h < n for h, n in zip(have, need)):
        return ("Not enough to learn from yet, in jobs with both a yes and a no: "
                + ", ".join(f"{h} of {n} {what}" for h, n, what in zip(have, need, ("decisions", "jobs", "recruiters"))))
    X, y, job = np.array([r[0] for r in rows], float), np.array([r[1] for r in rows]), np.array([r[2] for r in rows])
    now = np.ones(len(PARTS))  # the parts are points already, so today every point counts once
    learned, before = tried_on_others(X, y, job, now)
    result = f"{have[0]} decisions on {have[1]} jobs. In the right order: {before:.1%} now, {learned:.1%} with learned weights (tried on other jobs)."
    if learned - before < MIN_GAIN:
        return result + " Keep the weights."
    w = learn(X, y, job, now) * [WEIGHTS[p] for p in PARTS]
    if not w[0] + w[1]:
        return result + " But neither skills nor text would count, so keep the weights."
    w /= w[0] + w[1]  # skills and fit stay 100 points together
    return result + "\nWEIGHTS = " + repr({p: round(float(v), 3) for p, v in zip(PARTS, w)}) + (
        "\nRecruiters saw the score when they decided, so part of this only repeats it. Check the ranking on real jobs before using it.")


if __name__ == "__main__":
    print(main())
