# Dame's Intelligence Engine V2

This layer coordinates the existing Sports-Bot workers instead of creating competing collectors or paid LLM agents. Chief -> data/model/quality supervisors -> twelve deterministic specialists. Each specialist reports evidence, explicit state, ownership, and assigned work. The existing model-learning pipeline remains the statistical learner. The supervisor does not certify accuracy or promote a new model.

## Execution

- Every two hours (and initial main merge) the supervisor reads fresh saved artifacts, classifies overlapping abstention flags, detects missing inputs and unresolved per-game comparisons, and retains incident episodes across runs.
- Memory is written to a separate `intelligence-memory` branch, not to the collectors' main branch. Inspect `latest.json` and `memory.json` there after a successful production run.
- Recovery reuses the already deployed free-source planner and the existing exact-line and learning workflows. A trusted main run can request at most one allowlisted handoff per run, two attempts per rolling day, with a two-hour global cooldown and a 90-minute workflow cooldown. Existing active jobs block dispatch. No paid provider pull is added. A successful dispatch does not close an incident; new independent evidence is needed.
- A PR run is read-only and validates synthetic cases plus actual saved inputs. The original primary certification, odds budget, provenance rules and release gate remain unchanged.
- The injury specialist presently reads official NBA injury evidence; independent NFL injury verification is not implemented. Automated experiment promotion and novel recovery procedures remain out of scope until prospective validation supports them.

## Company accountability

Every worker has a supervisor, and each supervisor reports to the chief. Persistent scorecards in `latest.json` expose open, unverified, overdue, reopened and independently verified closed incident episodes, plus role-specific evidence. This assigns investigation responsibility, not blame. P0 capture deadlines target review within 30 minutes; P1 incidents within 120 minutes; elapsed time is assessed on each scheduled run and does not guarantee response latency. Recurring and overdue issues escalate to supervisors or the chief. Calibration waiting for independent outcomes is not treated as an overdue operations ticket. A successful dispatch cannot count as a closure. Existing logs and accuracy metrics stay separate from operational scorecards.
