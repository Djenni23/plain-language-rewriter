# Manual annotations

The assignment asks for the agreement between the fact checker and my own
reading, on a sample of at least ten documents. That agreement figure is only
worth something if the manual labels are mine, so nothing in this repository
writes them.

How I do it:

1. Run the evaluation. It writes one review sheet per document to
   `eval/results/review/<document-id>.md`, with the original and the rewrite
   side by side.
2. Create the empty sheet:

   ```bash
   python -m eval.run_eval --annotation-template
   ```

   This writes `manual_review.csv` with one row per document and an empty
   `human_verdict` column.
3. Read each review sheet from the top. The checker's own verdict is printed
   at the bottom of the sheet, after the texts, on purpose: reading it first
   would make me agree with it, and the figure would mean nothing.
4. Write `faithful` or `changed` in `human_verdict`, and a short reason in
   `note` whenever the answer was not obvious.
5. Run the evaluation again. Cached answers make this free, and the summary
   now carries the observed agreement, Cohen's kappa and the list of
   disagreements.

A row left empty is simply not counted. A verdict that is neither `faithful`
nor `changed` stops the run rather than being ignored, so a typo cannot
quietly change the reported agreement.
