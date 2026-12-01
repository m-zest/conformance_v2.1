# Mock OTP file (rehearsal only)

`tasks.csv` has the shape we expect from OTP's dataset: a task id, an English task description and a
difficulty label (Light, Medium, Heavy). It is built from our 46 English bank tickets; the label is our
scope rubric (`conformance_eval/scope.py`), not an OTP label. It has no heavy task.

Use it to rehearse `make otp-run MAPPING=config/otp.mapping.example.yaml`. Its numbers are not results:
the tickets are also in the router's training data.
