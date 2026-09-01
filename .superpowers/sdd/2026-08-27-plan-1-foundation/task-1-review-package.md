# Task 1 Review Package

## Commits
c88a748 feat: add JobResult and RunResult data models

## Stat
projects/resume-app/src/models.py        | 24 ++++++++++++++++++++++
projects/resume-app/tests/test_models.py | 34 ++++++++++++++++++++++++++++++++
2 files changed, 58 insertions(+)

## Diff
```diff
diff --git a/projects/resume-app/src/models.py b/projects/resume-app/src/models.py
new file mode 100644
index 0000000..79848bc
--- /dev/null
+++ b/projects/resume-app/src/models.py
@@ -0,0 +1,24 @@
+from dataclasses import dataclass, field
+from typing import List, Literal
+
+TriggeredBy = Literal["ui", "schedule", "claude-mobile"]
+
+@dataclass
+class JobResult:
+    title: str
+    company: str
+    location: str
+    posted_date: str
+    fit_score: int
+    gaps: List[str]
+    url: str
+    track: str
+
+@dataclass
+class RunResult:
+    run_id: str
+    track: str
+    triggered_by: TriggeredBy
+    started_at: str
+    completed_at: str
+    jobs: List[JobResult] = field(default_factory=list)

diff --git a/projects/resume-app/tests/test_models.py b/projects/resume-app/tests/test_models.py
new file mode 100644
index 0000000..ea50065
--- /dev/null
+++ b/projects/resume-app/tests/test_models.py
@@ -0,0 +1,34 @@
+from src.models import JobResult, RunResult
+
+def test_job_result_fields():
+    job = JobResult(
+        title="VP of Engineering",
+        company="Acme Corp",
+        location="Remote, US",
+        posted_date="2026-08-25",
+        fit_score=82,
+        gaps=["MLOps", "team size >50"],
+        url="https://linkedin.com/jobs/123",
+        track="generic-saas",
+    )
+    assert job.title == "VP of Engineering"
+    assert job.fit_score == 82
+    assert "MLOps" in job.gaps
+
+def test_run_result_fields():
+    job = JobResult(
+        title="VP of Engineering", company="Acme", location="Remote, US",
+        posted_date="2026-08-25", fit_score=82, gaps=[], url="https://example.com",
+        track="generic-saas",
+    )
+    run = RunResult(
+        run_id="2026-08-27-0800",
+        track="generic-saas",
+        triggered_by="ui",
+        started_at="2026-08-27T08:00:00",
+        completed_at="2026-08-27T08:02:00",
+        jobs=[job],
+    )
+    assert run.run_id == "2026-08-27-0800"
+    assert len(run.jobs) == 1
+    assert run.triggered_by == "ui"
```

## Test evidence
2 passed in 0.01s
