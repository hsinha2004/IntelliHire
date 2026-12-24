"""Measures the match score on labelled resume-job pairs. Nothing here runs on the site.

  python training/ranking.py measure   compares the score with simpler methods on the test jobs
  python training/ranking.py weights   tries every split between skills and fit on the training jobs (WEIGHTS comes from here:
                                       about the same from 0.2 to 0.5 for skills, and 0.4 was taken because people can act on skills)
  python training/ranking.py tune      fine-tunes MiniLM and tries it on unseen pairs (needs a graphics card, about 15 minutes)

The fine-tuned model is NOT used (2026-12-24). On unseen pairs of the dataset it was trained on it was better (test AUC 0.70 instead
of 0.63), but on a second dataset it was worse (0.60 instead of 0.69), and so was every blend with the published model: it had learned
how one dataset was labelled. Those numbers are from when texts were cut into pieces of 200 words. Try again when there are labels
from this site.

Data in training/data/, not in this repository: train.csv and test.csv of huggingface.co/datasets/cnamuangtoun/resume-job-description-fit
(names no licence); for "tune" also the .json files of huggingface.co/datasets/netsol/resume-score-details in second/ (some hold real
people's contact details: never publish them or train on them). No resume from the site is used.
After new weights, raise SCORE_VERSION (routes/applications.py) and CACHE_VERSION (routes/live_jobs.py)."""
import csv
import json
import os
import random
import sys
from pathlib import Path

import numpy as np
import torch
from sentence_transformers import SentenceTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics import roc_auc_score

DATA = Path(__file__).resolve().parent / "data"
BACKEND = DATA.parent.parent / "backend"
os.environ.setdefault("MONGO_URI", "mongodb://localhost:27017/?serverSelectionTimeoutMS=200")  # nlp.py connects; nothing is read or written
os.chdir(BACKEND)
sys.path.insert(0, str(BACKEND))
from nlp import KEPT_TEXT_CHARS, WEIGHTS, nlp_pipeline  # noqa: E402

BASE = "all-MiniLM-L6-v2"
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
LAYERS, EPOCHS, RATE = 3, 4, 5e-5
JOBS, RESUMES, CHUNKS = 4, 8, 4  # in one batch: jobs, resumes of each, and pieces of one text
FOLDS, BLENDS = 5, (0.0, 0.25, 0.5, 0.75, 1.0)


def pairs():
    """[(resume, job, 0 unsuitable / 1 potential / 2 good, "train" or "test")]"""
    csv.field_size_limit(10**9)
    grade = {"No Fit": 0, "Potential Fit": 1, "Good Fit": 2}
    return [(r["resume_text"], r["job_description_text"], grade[r["label"]], split) for split in ("train", "test")
            for r in csv.DictReader(open(DATA / f"{split}.csv", encoding="utf-8"))]


def tune(rows, seed=0):
    """MiniLM with its top layers trained to give a better resume of a job a higher cosine than a worse one."""
    random.seed(seed)
    torch.manual_seed(seed)
    model = published()
    # the word vectors and the lower layers stay as published: the pairs are few
    top = tuple(f"layer.{5 - i}." for i in range(LAYERS))
    for name, p in model.named_parameters():
        p.requires_grad = any(t in name for t in top)
    pieces = {t: nlp_pipeline.chunks(t) for t in dict.fromkeys(t for r in rows for t in r[:2])}
    keys = [(t, i) for t in pieces for i in range(len(pieces[t]))]
    tokens = {(t, i): model.tokenizer(pieces[t][i], truncation=True, max_length=256)["input_ids"] for t, i in keys}
    before = dict(zip(keys, model.encode([pieces[t][i] for t, i in keys], batch_size=32, convert_to_tensor=True).cpu()))

    of_job = {}
    for resume, job, y, *_ in rows:
        of_job.setdefault(job, []).append((resume, y))

    def batches():
        groups = []
        for job, resumes in of_job.items():
            random.shuffle(resumes)
            groups += [(job, resumes[i:i + RESUMES]) for i in range(0, len(resumes), RESUMES)]
        random.shuffle(groups)
        return [groups[i:i + JOBS] for i in range(0, len(groups), JOBS)]

    learning = [p for p in model.parameters() if p.requires_grad]
    optimizer = torch.optim.AdamW([{"params": [p for p in learning if p.dim() > 1], "weight_decay": 0.01},
                                   {"params": [p for p in learning if p.dim() == 1], "weight_decay": 0.0}], lr=RATE)
    steps = EPOCHS * len(batches())
    warm = max(1, steps // 10)
    schedule = torch.optim.lr_scheduler.LambdaLR(optimizer, lambda s: min((s + 1) / warm, max(0.0, (steps - s) / (steps - warm))))
    model.train()
    for _ in range(EPOCHS):
        for batch in batches():
            here = [(resume, job, y) for job, resumes in batch for resume, y in resumes]
            texts = list(dict.fromkeys(t for r in here for t in r[:2]))
            used = [(t, i) for t in texts for i in sorted(random.sample(range(len(pieces[t])), min(CHUNKS, len(pieces[t]))))]
            ids = torch.nn.utils.rnn.pad_sequence([torch.tensor(tokens[k]) for k in used], batch_first=True, padding_value=model.tokenizer.pad_token_id)
            mask = (torch.arange(ids.shape[1])[None] < torch.tensor([len(tokens[k]) for k in used])[:, None]).long()
            with torch.autocast(DEVICE, dtype=torch.float16, enabled=DEVICE == "cuda"):
                vectors = model({"input_ids": ids.to(DEVICE), "attention_mask": mask.to(DEVICE)})["sentence_embedding"].float()
            at = {t: n for n, t in enumerate(texts)}
            whole = torch.zeros(len(texts), vectors.shape[1], device=DEVICE).index_add(0, torch.tensor([at[t] for t, _ in used], device=DEVICE), vectors)
            whole = torch.nn.functional.normalize(whole, dim=1)
            jobs = torch.tensor([at[r[1]] for r in here], device=DEVICE)
            cosine = 20 * (whole[[at[r[0]] for r in here]] * whole[jobs]).sum(1)
            grade = torch.tensor([r[2] for r in here], device=DEVICE)
            # Every worse pair minus every better one should be negative. Two resumes of one job count twice as much as two of different jobs.
            gap = cosine[:, None] - cosine[None, :] - 0.7 * (jobs[:, None] != jobs[None, :])
            loss = torch.logsumexp(torch.cat([torch.zeros(1, device=DEVICE), gap[grade[:, None] < grade[None, :]]]), 0)
            # and no vector should move far from the published model, which knows far more than these pairs can teach
            moved = 1 - (vectors * torch.stack([before[k] for k in used]).to(DEVICE)).sum(1)
            (loss + 10 * moved.mean()).backward()
            torch.nn.utils.clip_grad_norm_(learning, 1.0)
            optimizer.step()
            schedule.step()
            optimizer.zero_grad()
    return model.eval()


def fit(model, rows):
    """The cosine of each pair, as the site computes it."""
    vector = {}
    for t in dict.fromkeys(t for r in rows for t in r[:2]):
        v = model.encode(nlp_pipeline.chunks(t[:KEPT_TEXT_CHARS]), convert_to_numpy=True, show_progress_bar=False).mean(0)
        vector[t] = v / np.linalg.norm(v)
    return np.array([vector[r[0]] @ vector[r[1]] for r in rows])


def published():
    return SentenceTransformer(BASE, device=DEVICE)


def quality(score, rows, good=2):
    """AUC over all pairs, then MAP, NDCG@5 and P@5 averaged over jobs with both kinds of resume. Equal scores are ordered at random."""
    keep = [i for i, r in enumerate(rows) if r[2] == 0 or r[2] >= good]
    score, y = np.asarray(score)[keep], np.array([rows[i][2] > 0 for i in keep], float)
    job = np.array([rows[i][1] for i in keep])
    discount = 1 / np.log2(np.arange(2, 7))
    ranks = []
    for j in np.unique(job):
        s, t = score[job == j], y[job == j]
        if t.min() == t.max():
            continue
        tries = []
        for seed in range(30 if len(np.unique(s)) < len(s) else 1):
            r = t[np.lexsort((np.random.default_rng(seed).random(len(s)), -s))]
            top, best = r[:5], np.sort(r)[::-1][:5]
            tries.append((np.mean((np.cumsum(r) / np.arange(1, len(r) + 1))[r == 1]), top @ discount[:len(top)] / (best @ discount[:len(best)]), top.mean()))
        ranks.append(np.mean(tries, 0))
    return (roc_auc_score(y, score), *np.mean(ranks, 0))


def show(name, score, rows):
    for good, label in ((2, "good"), (1, "good or potential")):
        print(f"{name:28} {label:18}", "  ".join(f"{m} {v:.3f}" for m, v in zip(("AUC", "MAP", "NDCG@5", "P@5"), quality(score, rows, good))))


def site_results(rows, fits):
    """match_resume_to_job for each pair, with these fits in place of the model's."""
    known = {(r[0], r[1]): float(f) for r, f in zip(rows, fits)}
    nlp_pipeline.calculate_similarity = lambda a, b: known[a, b]
    skills = {t: nlp_pipeline.resume_skills(t) for t in {r[0] for r in rows}}
    asked = {t: nlp_pipeline.extract_skills(nlp_pipeline.preprocess_text(t)) for t in {r[1] for r in rows}}
    return [nlp_pipeline.match_resume_to_job(r[0], r[1], skills[r[0]], asked[r[1]]) for r in rows]


def measure():
    rows = pairs()
    test = [r for r in rows if r[3] == "test"]
    words = TfidfVectorizer(stop_words="english", sublinear_tf=True).fit(list(dict.fromkeys(t for r in rows if r[3] == "train" for t in r[:2])))
    show("TF-IDF", np.asarray(words.transform([r[0] for r in test]).multiply(words.transform([r[1] for r in test])).sum(1)).ravel(), test)
    fits = fit(published(), test)
    results = site_results(test, fits)
    show("MiniLM only", fits, test)
    show("Skills only", [r["skill_match_ratio"] for r in results], test)
    show("IntelliHire", [r["similarity_score"] for r in results], test)


def weights():
    train = [r for r in pairs() if r[3] == "train"]
    fits = fit(published(), train)
    results = site_results(train, fits)
    named = [n for n, r in enumerate(results) if "skills" in r["parts"]]  # a job that names no known skill has no split
    skills = np.array([results[n]["skill_match_ratio"] for n in named]) / 100
    for share in np.arange(0, 1.01, 0.1):
        show(f"skills {share:.1f}, fit {1 - share:.1f}", share * skills + (1 - share) * fits[named], [train[n] for n in named])
    print("now:", WEIGHTS)


def second():
    """The other dataset, in the shape of pairs(): a match is 2, a mismatch 0."""
    found = []
    for path in sorted((DATA / "second").glob("*match_*.json")):
        given = json.loads(path.read_text(encoding="utf-8"))["input"]
        if isinstance(given.get("resume"), str) and isinstance(given.get("job_description"), str):
            found.append((given["resume"], given["job_description"], 2 if path.name.startswith("match_") else 0, "second"))
    return found


def try_tuned():
    """Every blend of the published (0) and the fine-tuned model (1), on pairs whose resume AND job the model never saw. Nearly every
    resume of the test half is in the training half too, so a model trained on all of it would have seen them."""
    train, other, order = [r for r in pairs() if r[3] == "train"], second(), random.Random(7)
    fold = []
    for column in (0, 1):
        names = sorted({r[column] for r in train})
        order.shuffle(names)
        fold.append({name: n % FOLDS for n, name in enumerate(names)})
    torch.cuda.set_per_process_memory_fraction(0.65)  # past the card's own memory Windows takes the computer's
    start = {k: v.cpu().clone() for k, v in published().state_dict().items()}
    unseen, fits = [], {blend: [] for blend in BLENDS}
    for f in range(FOLDS):
        held = [r for r in train if fold[0][r[0]] == fold[1][r[1]] == f]
        model = tune([r for r in train if fold[0][r[0]] != f and fold[1][r[1]] != f])
        tuned = {k: v.cpu().clone() for k, v in model.state_dict().items()}
        unseen += held
        for blend in BLENDS:
            model.load_state_dict({k: torch.lerp(start[k], tuned[k], blend) if start[k].is_floating_point() else start[k] for k in start})
            fits[blend] += list(fit(model, held))
            if f == 0:
                show(f"blend {blend}, second dataset", fit(model, other), other)
    for blend in BLENDS:
        show(f"blend {blend}, same dataset", fits[blend], unseen)


if __name__ == "__main__":
    {"measure": measure, "weights": weights, "tune": try_tuned}[sys.argv[1]]()
