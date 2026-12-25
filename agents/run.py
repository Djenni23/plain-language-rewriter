"""Run the whole pipeline on one document, and stop at the human checkpoint.

This is the entry point to record for the demo video: it shows one complete
run, the fact checker's findings, and the approval prompt refusing to release
anything until a person decides.

    python -m agents.run data/sample/fr_logement.txt --lang fr
    python -m agents.run doc.txt --lang en --offline      # no API key needed
    python -m agents.run doc.txt --lang en --yes "Djeneba Diallo"

With ``--offline`` no model is called: each passage is echoed back unchanged
and every pair is reported as faithful. Nothing is sent anywhere and nothing
is billed. It exists so the pipeline and the checkpoint can be demonstrated
without a key; it is not an evaluation mode and it proves nothing about
rewriting quality.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from mcp_server.readability import Language

from .client import CachingClient, LLMClient
from .pipeline import Pipeline, ReleaseRefused, approve, reject

PROJECT_ROOT = Path(__file__).resolve().parents[1]

OFFLINE_NOTE = (
    "OFFLINE MODE: no model was called. Each passage is echoed back unchanged "
    "instead of being rewritten, so the readability change is zero by "
    "construction. This demonstrates the pipeline and the checkpoint; it says "
    "nothing about rewriting quality."
)


class OfflineClient:
    """A stand-in for the model, for demonstrating the pipeline without a key.

    It answers a rewrite request by echoing the passage back unchanged, and a
    fact-check request by reporting the pair as faithful. Echoing is the only
    honest stand-in: any invented "simplification" would drop figures and make
    the run look like a meaning change that no model actually made.
    """

    model = "offline"

    def complete(self, *, system: str, user: str, max_tokens: int = 2048,
                 temperature: float = 0.0):
        from .client import Completion

        if "--- PASSAGE ---" in user:
            body = user.split("--- PASSAGE ---", 1)[1]
            text = body.rsplit("--- END PASSAGE ---", 1)[0].strip()
        else:
            text = json.dumps({"verdict": "faithful", "issues": []})
        return Completion(text=text, model=self.model,
                          input_tokens=len(user) // 4, output_tokens=len(text) // 4)


def build_client(offline: bool, model: str | None) -> tuple[LLMClient, bool]:
    """Return the client to use, and whether it is a real one."""
    if offline:
        return OfflineClient(), False

    from .client import AnthropicClient  # imported late: needs the SDK and a key

    return CachingClient(AnthropicClient(model=model)), True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path, help="the text file to rewrite")
    parser.add_argument("--lang", choices=["fr", "en"], required=True)
    parser.add_argument("--max-words", type=int, default=350,
                        help="word budget per section (default 350)")
    parser.add_argument("--out", type=Path, default=PROJECT_ROOT / "out",
                        help="where the pending and released files go")
    parser.add_argument("--model", default=None,
                        help="model id; defaults to CLAUDE_MODEL from .env")
    parser.add_argument("--offline", action="store_true",
                        help="do not call any model; demonstrate the pipeline only")
    parser.add_argument("--yes", metavar="NAME", default=None,
                        help="approve as NAME without the interactive prompt")
    parser.add_argument("--override-block", action="store_true",
                        help="with --yes, release even when the fact checker blocked it")
    args = parser.parse_args(argv)

    if not args.document.is_file():
        parser.error(f"no such file: {args.document}")

    load_dotenv(PROJECT_ROOT / ".env")
    text = args.document.read_text(encoding="utf-8")
    language: Language = args.lang  # type: ignore[assignment]

    try:
        client, real = build_client(args.offline, args.model)
    except RuntimeError as exc:
        print(f"\n{exc}\n\nRun with --offline to try the pipeline without a key.",
              file=sys.stderr)
        return 2

    if not real:
        print(f"\n*** {OFFLINE_NOTE}\n")

    pipeline = Pipeline(client, max_words=args.max_words, output_dir=args.out)
    document = pipeline.propose(args.document.stem, text, language)

    print(document.review_summary())
    print()
    print(f"Proposal written to {args.out / 'pending' / (document.document_id + '.json')}")
    usage = document.usage
    print(
        f"Tokens: {usage['total_tokens']} "
        f"({usage['billed_calls']} billed calls, {usage['cached_calls']} from cache)  "
        f"cost: {usage['cost_usd'] if usage['cost_usd'] is not None else 'unknown'}"
    )
    if usage["cost_usd"] is None and real:
        print(f"  ({usage['cost_note']})")

    # ------------------------------------------------------------------
    # The human checkpoint. Nothing above this line released anything.
    # ------------------------------------------------------------------
    print("\n" + "=" * 62)
    print("HUMAN CHECKPOINT — nothing has been released yet.")
    print("=" * 62)

    if args.yes:
        decision = approve(document, args.yes, override_block=args.override_block,
                           note="approved non-interactively with --yes")
    else:
        if not sys.stdin.isatty():
            print("No terminal to ask on, and --yes was not given. Nothing released.")
            return 0
        answer = input("\nRelease this document? Type 'yes' to approve: ").strip()
        if answer.lower() != "yes":
            reject(document, input("Your name: ").strip() or "unknown")
            print("Rejected. Nothing was released.")
            return 0
        name = input("Your name, for the approval record: ").strip()
        try:
            decision = approve(document, name)
        except ValueError as exc:
            print(f"{exc}  Nothing was released.")
            return 1
        if document.blocked:
            confirm = input(
                "\nThe fact checker blocked this document. Release anyway? "
                "Type 'override' to confirm: "
            ).strip()
            if confirm.lower() != "override":
                print("Not released.")
                return 0
            decision = approve(document, name, override_block=True,
                               note="override confirmed at the prompt")

    try:
        path = pipeline.release(document, decision)
    except ReleaseRefused as exc:
        print(f"\nRelease refused: {exc}")
        return 1

    print(f"\nReleased to {path}")
    print(f"Approval recorded by {decision.approved_by} at {decision.decided_at}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
