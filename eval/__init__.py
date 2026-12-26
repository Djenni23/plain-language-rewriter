"""The evaluation suite (requirement R5).

Four modules, each testable on its own:

``corpus``     loads and validates the 30 public documents and their sources
``agreement``  Cohen's kappa and the confusion matrix for the manual check
``metrics``    turns raw run records into the figures the report quotes
``run_eval``   the command that runs everything and writes the results

No figure in the report is typed by hand. Everything the report states about
the evaluation is printed by ``python -m eval.run_eval`` and stored under
``eval/results/``.
"""
