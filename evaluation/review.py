"""Export the canonical annotations as a browsable Markdown review sheet."""

from evaluation.dataset import ROOT, load_dataset


def write_review(path=ROOT / "review.md"):
    examples = load_dataset()
    with path.open("w", encoding="utf-8") as file:
        def line(text=""):
            print(text, file=file)

        line("# Dataset annotation review")
        line()
        line("Edit the canonical `dataset.jsonl` by example ID. See [review instructions](README.md).")
        line("Open each screenshot in the listed order. Compare candidate findings with Annexure 1.")
        for split in ("development", "test"):
            line()
            line(f"## {split.title()}")
            for example in examples:
                if example.split != split:
                    continue
                line()
                line(f"### {example.example_id} · {example.primary_scenario} · {example.review_status}")
                line()
                line(f"Scenario family: `{example.scenario_group}`")
                line()
                if example.text:
                    line(f"> {example.text}")
                else:
                    for index, (name, transcript) in enumerate(
                        zip(example.screenshot_paths, example.screen_transcripts, strict=True), start=1
                    ):
                        line(f"- [Screen {index}]({name}) — {' / '.join(transcript.splitlines())}")
                line()
                line(example.label_reasoning)
                line()
                if not example.expected_findings:
                    line("Expected findings: none.")
                for finding in example.expected_findings:
                    screen = f", screen {finding.source_screen}" if finding.source_screen else ""
                    line(f"- **{finding.pattern_id}** ({finding.clause}{screen}) · "
                         f"{finding.evidence_status} · {finding.evidence_type}")
                    line(f"  - Evidence: {finding.evidence}")
                    line(f"  - Reasoning: {finding.label_reasoning}")
                    for item in finding.missing_evidence:
                        line(f"  - To verify: {item}")


if __name__ == "__main__":
    write_review()
