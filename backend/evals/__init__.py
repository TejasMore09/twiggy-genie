"""Runs the 40 sample requests against Genie and grades the results. See DESIGN.md section 11.

`dataset.py` holds the facts, `expected.py` says what each request should lead to, `genie.py`
talks to a running Genie, `record.py` is what it writes down, `grade.py` judges that record,
`report.py` adds everything up, and `run.py` is the command.
"""
