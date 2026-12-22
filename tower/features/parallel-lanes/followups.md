# Follow-ups: parallel-lanes

What the run left for later: minor findings of passing reviews, the findings a level 2 ticket passed with after 2 review rounds, and Done when checks this host could not pass. Each is a candidate for a cleanup ticket.

## 01-enforce-each-tasks-footprint-in-its-proof (left for later)

- 1. minor src/sky_tower_orchestrator/proof/tree.py (`_TOOL_NAMES`): coverage with a custom output folder (`coverage html -d reports/cov`) is still charged, matching the ruling; optionally accept a folder whose .gitignore sits next to coverage_html.js or status.json. (single review)
- 2. minor .gitignore (outside Touches): CI's `pytest --cov=src --cov-report=xml` writes .coverage and coverage.xml at the root, not ignored; an honest attempt running it gets them charged (one retry). Add them to .gitignore as a follow-up. (single review)
- 3. minor tree.py (`_tool_folder`): htmlcov at any depth is exempt (forgeable, as ruled; ticket 09 is the cure). (single review)
- 4. minor tree.py at 399 lines; move tool-folder constants and _tool_folder out on the next change. (single review)
